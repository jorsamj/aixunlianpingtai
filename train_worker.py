import argparse
import json
import math
import os
import shutil
import sys
import tempfile
import time
import traceback
from datetime import datetime
from pathlib import Path

from platform_core.training_precision import (
    normalize_training_precision,
    ultralytics_amp_value,
    verify_effective_training_precision,
    preflight_worker_amp,
    scoped_worker_amp_check,
    require_local_training_weight,
)


def now_iso():
    from datetime import timezone
    return datetime.now(timezone.utc).isoformat()


def read_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


# Bounded window for the whole-file atomic replacement. Windows readers may hold
# the record open for a moment; a persistent denial is still raised, never
# swallowed into a lost progress/cancellation/finalization fact.
JOB_RECORD_REPLACE_DEADLINE_SECONDS = 15.0

# Persisted execution generation of this Worker process (``--execution-attempt``).
# The shared job record fences writes so an older attempt cannot clobber a newer
# one; legacy/remote launches do not carry an identity and are not fenced.
EXECUTION_ATTEMPT = None


def write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
            descriptor = -1
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        deadline = None
        delay = 0.005
        while True:
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                # Another process may be reading the record. Retry briefly, then
                # surface the failure instead of silently dropping the update.
                if deadline is None:
                    deadline = time.monotonic() + JOB_RECORD_REPLACE_DEADLINE_SECONDS
                if time.monotonic() >= deadline:
                    raise
                time.sleep(delay)
                delay = min(0.2, delay * 2)
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        temporary.unlink(missing_ok=True)


def update_job(job_file: Path, **kwargs):
    from platform_core.training_timing import update_job as update_training_job
    return update_training_job(job_file, kwargs, writer=write_json, attempt=EXECUTION_ATTEMPT)


def publish_startup_stage(job_file: Path, stage: str, message: str, progress_percent: float, **extra):
    update_job(
        job_file,
        status="running",
        startup_stage=str(stage),
        current_item=str(message),
        message=str(message),
        progress_percent=float(progress_percent),
        **extra,
    )


def training_failure_metadata(job_file: Path, error: Exception):
    job = read_json(job_file, {})
    context = " ".join(
        str(job.get(key) or "")
        for key in ("startup_stage", "current_item", "message")
    ).lower()
    if any(token in context for token in ("final_validation", "验证", "盲测", "评测")):
        stage = "final_validation"
    elif any(token in context for token in ("finalizing", "产物", "归档", "checkpoint")):
        stage = "post_training"
    else:
        stage = "training_process"
    return {
        "error": str(error),
        "error_type": type(error).__name__,
        "failure_stage": stage,
    }


def as_bool(v):
    return str(v).strip().lower() in {"1", "true", "yes", "on"}


def parse_cache(v):
    text = str(v).strip()
    low = text.lower()
    if low in {"false", "0", "no", "off", "none", ""}:
        return False
    if low in {"true", "1", "yes", "on"}:
        return True
    if low in {"ram", "disk"}:
        return low
    raise ValueError("cache 只支持 False / True / ram / disk")


def resolve_training_model(model_arg: str, pretrained: bool) -> str:
    """When 'pretrained' is off, do not silently keep training from an already-loaded .pt checkpoint."""
    if pretrained:
        return model_arg
    p = Path(model_arg)
    name = p.name if p.name else model_arg
    if name.lower().endswith('.yaml') or name.lower().endswith('.yml'):
        return model_arg
    if name.lower().endswith('.pt'):
        stem = Path(name).stem
        # Official Ultralytics model names can be reconstructed from packaged YAML definitions.
        if re_official_yolo_name(stem):
            return stem + '.yaml'
        raise ValueError(
            "已关闭预训练权重，但当前选择的是自定义 .pt 权重。自定义 .pt 已经包含权重，无法自动变成随机初始化模型；"
            "请重新勾选‘加载所选权重’，或选择官方 YOLO 基础模型后再关闭。"
        )
    return model_arg


def re_official_yolo_name(stem: str) -> bool:
    import re
    # yolo11n / yolo11s / yolo11m / yolo11l / yolo11x and newer official naming families.
    return bool(re.fullmatch(r"yolo(?:v?\d+|\d+)[nslmx](?:-[a-z]+)?", stem.lower()))



def metric_value(metrics, key):
    if not isinstance(metrics, dict):
        return None
    key = (key or "map50").lower()
    aliases = {
        "precision": ["metrics/precision(b)", "precision", "box_precision"],
        "recall": ["metrics/recall(b)", "recall", "box_recall"],
        "map50": ["metrics/map50(b)", "map50", "metrics/mAP50(B)"],
        "map50-95": ["metrics/map50-95(b)", "map", "metrics/mAP50-95(B)"],
    }
    for wanted in aliases.get(key, aliases["map50"]):
        for k, v in metrics.items():
            if str(k).lower() == str(wanted).lower():
                try: return float(v)
                except Exception: pass
    return None


def build_report_from_metrics(metrics_obj, names=None):
    """Report only measured Ultralytics classes, indexed by real class IDs.

    box.p/r/ap50/ap are compact arrays in ap_class_index order. box.maps
    is a dense array indexed by class_id, and its entries for unmeasured
    classes are *not* independent AP observations. Never mix those shapes.
    """
    import math

    report = {"metrics": {}, "per_class": [], "weak_labels": []}
    try:
        for key, value in (getattr(metrics_obj, "results_dict", {}) or {}).items():
            try:
                number = float(value)
                if math.isfinite(number):
                    report["metrics"][str(key)] = round(number, 6)
            except (TypeError, ValueError, OverflowError):
                continue

        box = getattr(metrics_obj, "box", None)
        if box is None:
            return report

        def values(name):
            value = getattr(box, name, None)
            if value is None:
                return []
            # NumPy arrays have an ambiguous truth value. In particular,
            # "list(ndarray or [])" raises for multiple measured classes.
            return list(value)

        ids = [int(value) for value in values("ap_class_index")]
        pvals = values("p")
        rvals = values("r")
        ap50 = values("ap50")
        ap = values("ap")
        maps = values("maps")
        if not ids and not any((pvals, rvals, ap50, ap)):
            return report
        if not ids:
            raise ValueError("Ultralytics per-class metrics lack ap_class_index")
        if any(value < 0 for value in ids) or len(set(ids)) != len(ids):
            raise ValueError("Ultralytics ap_class_index contains invalid or duplicate class IDs")
        for label, data in (("p", pvals), ("r", rvals), ("ap50", ap50), ("ap", ap)):
            if data and len(data) != len(ids):
                raise ValueError(
                    f"Ultralytics {label} and ap_class_index lengths disagree"
                )
        if not any((pvals, rvals, ap50, ap)):
            raise ValueError("Ultralytics ap_class_index has no measured per-class metrics")

        catalog = names if names is not None else (getattr(metrics_obj, "names", {}) or {})
        def class_name(class_id):
            if isinstance(catalog, dict):
                return str(catalog.get(class_id, catalog.get(str(class_id), class_id)))
            if isinstance(catalog, (list, tuple)) and class_id < len(catalog):
                return str(catalog[class_id])
            return str(class_id)

        for position, class_id in enumerate(ids):
            def measurement(data):
                if not data:
                    return None
                value = float(data[position])
                if not math.isfinite(value):
                    raise ValueError("Ultralytics per-class metric is non-finite")
                return value

            # Prefer the compact AP@.5:.95 observation, never maps[position]:
            # box.maps is indexed by actual class_id (and populates absent
            # classes with a *global mean*, which must not become measured).
            map95 = measurement(ap)
            if map95 is None and class_id < len(maps):
                map95 = float(maps[class_id])
                if not math.isfinite(map95):
                    raise ValueError("Ultralytics class mAP is non-finite")
            report["per_class"].append({
                "class_id": class_id,
                "label": class_name(class_id),
                "precision": measurement(pvals),
                "recall": measurement(rvals),
                "map50": measurement(ap50),
                "map50_95": map95,
            })
        ranked = sorted(
            report["per_class"],
            key=lambda row: (
                row["recall"] if row["recall"] is not None else 2,
                row["map50"] if row["map50"] is not None else 2,
            ),
        )
        report["weak_labels"] = [
            row["label"] for row in ranked[:3]
            if (row["recall"] is not None and row["recall"] < 0.75)
            or (row["map50"] is not None and row["map50"] < 0.75)
        ]
    except Exception as error:
        # Keep aggregate metrics but never present a partially misaligned
        # per-class report as trusted category truth.
        report["per_class"] = []
        report["weak_labels"] = []
        report["report_error"] = str(error)
    return report

def _iou_xyxy(a, b):
    x1=max(a[0],b[0]); y1=max(a[1],b[1]); x2=min(a[2],b[2]); y2=min(a[3],b[3])
    inter=max(0.0,x2-x1)*max(0.0,y2-y1)
    aa=max(0.0,a[2]-a[0])*max(0.0,a[3]-a[1]); bb=max(0.0,b[2]-b[0])*max(0.0,b[3]-b[1])
    return inter/max(1e-9,aa+bb-inter)

def _select_validation_error_images(img_dir, lab_dir, max_images=200):
    """Stable label-stratified sample; never use lexicographic first-N Val files.

    Label presence and empty annotations are the only known strata here. Camera,
    lighting and time provenance cannot be inferred from arbitrary filenames.
    """
    import hashlib
    files = [path for path in img_dir.iterdir() if path.is_file() and path.suffix.lower()
             in {'.jpg', '.jpeg', '.png', '.bmp', '.webp'}]
    limit = min(len(files), max(0, int(max_images or 200)))
    strata = {}
    for path in files:
        label_path = lab_dir / (path.stem + '.txt')
        labels = set()
        try:
            if label_path.is_file():
                for line in label_path.read_text(encoding='utf-8').splitlines():
                    parts = line.split()
                    if len(parts) >= 5:
                        labels.add(str(int(float(parts[0]))))
        except (OSError, ValueError, OverflowError):
            labels.add('__invalid_label__')
        if not labels:
            labels.add('__empty_label__')
        for label in labels:
            strata.setdefault(label, []).append(path)
    def priority(path):
        return hashlib.sha256(path.name.encode('utf-8')).digest()
    for members in strata.values():
        members.sort(key=priority)
    # Rare class/empty-label buckets go first, followed by balanced sampling.
    order = sorted(strata, key=lambda label: (len(strata[label]), label))
    selected, seen = [], set()
    offsets = {label: 0 for label in order}
    while len(selected) < limit:
        progressed = False
        for label in order:
            members = strata[label]
            while offsets[label] < len(members) and members[offsets[label]] in seen:
                offsets[label] += 1
            if offsets[label] >= len(members):
                continue
            member = members[offsets[label]]
            offsets[label] += 1
            seen.add(member)
            selected.append(member)
            progressed = True
            if len(selected) == limit:
                break
        if not progressed:
            break
    return selected, {"split": "val", "method": "label_stratified_sha256_v1",
                      "population_images": len(files), "sampled_images": len(selected),
                      "strata_population": {label: len(rows) for label, rows in sorted(strata.items())},
                      "note": "仅用于训练完成后的 Val 抽样误差诊断，不能替代冻结独立 Test；未对摄像头/时段/光照做无证据分层"}


def analyze_detection_errors(model, data_yaml, device='cpu', max_images=200, iou_threshold=0.5, conf=0.25, sampling_info=None):
    """Compare predictions against YOLO ground truth on validation images.
    Returns sample-level FP/FN details; no VLM/LLM judgement is used.
    """
    root=Path(data_yaml).resolve().parent
    img_dir=root/'images'/'val'; lab_dir=root/'labels'/'val'
    if not img_dir.exists(): return []
    names=getattr(model,'names',{}) or {}
    files, sample_evidence = _select_validation_error_images(img_dir, lab_dir, max_images)
    if isinstance(sampling_info, dict):
        sampling_info.update(sample_evidence)
    errors=[]
    for image_path in files:
        try:
            from PIL import Image
            with Image.open(image_path) as im: w,h=im.size
            gt=[]
            label_path=lab_dir/(image_path.stem+'.txt')
            if label_path.exists():
                for line in label_path.read_text(encoding='utf-8').splitlines():
                    parts=line.strip().split()
                    if len(parts)<5: continue
                    cid=int(float(parts[0])); cx,cy,bw,bh=map(float,parts[1:5])
                    gt.append({'class_id':cid,'box':[(cx-bw/2)*w,(cy-bh/2)*h,(cx+bw/2)*w,(cy+bh/2)*h]})
            rr=model.predict(source=str(image_path),conf=conf,iou=iou_threshold,device=device,verbose=False)
            r=rr[0] if rr else None; pred=[]
            if r is not None and getattr(r,'boxes',None) is not None:
                xyxy=r.boxes.xyxy.detach().cpu().tolist(); cls=r.boxes.cls.detach().cpu().tolist(); cf=r.boxes.conf.detach().cpu().tolist()
                pred=[{'class_id':int(c),'box':list(map(float,b)),'confidence':float(q)} for b,c,q in zip(xyxy,cls,cf)]
            matched_gt=set(); matched_pred=set()
            pairs=[]
            for pi,pd in enumerate(pred):
                for gi,g in enumerate(gt):
                    if pd['class_id']!=g['class_id']: continue
                    iv=_iou_xyxy(pd['box'],g['box'])
                    if iv>=iou_threshold: pairs.append((iv,pi,gi))
            for _,pi,gi in sorted(pairs,reverse=True):
                if pi in matched_pred or gi in matched_gt: continue
                matched_pred.add(pi);matched_gt.add(gi)
            fn=[g for gi,g in enumerate(gt) if gi not in matched_gt];fp=[pd for pi,pd in enumerate(pred) if pi not in matched_pred]
            if fn or fp:
                def nm(cid):
                    if isinstance(names,dict): return str(names.get(cid,cid))
                    return str(names[cid] if cid<len(names) else cid)
                errors.append({'image':image_path.name,'false_negative_count':len(fn),'false_positive_count':len(fp),'false_negative_labels':sorted({nm(x['class_id']) for x in fn}),'false_positive_labels':sorted({nm(x['class_id']) for x in fp})})
        except Exception as e:
            errors.append({'image':image_path.name,'analysis_error':str(e)})
    return errors


def _json_from_ai_response(data):
    if isinstance(data, dict):
        if isinstance(data.get("result"), dict): return data["result"]
        if isinstance(data.get("data"), dict): return data["data"]
        if "action" in data: return data
        for key in ["text", "content", "response", "raw", "message"]:
            if isinstance(data.get(key), str):
                data = data[key]; break
        else:
            return data
    if not isinstance(data, str): return {}
    import re
    m=re.search(r'\{.*\}', data.strip(), flags=re.S)
    if not m: return {}
    try:return json.loads(m.group(0))
    except:return {}


def _call_ai_model(cfg, image_path, prompt):
    import base64, requests
    url=str(cfg.get("detect_url") or cfg.get("base_url") or "").strip()
    if not url: raise RuntimeError("AI模型接口为空")
    headers=dict(cfg.get("headers_json") or {})
    if cfg.get("api_key"): headers.setdefault("Authorization", f"Bearer {cfg.get('api_key')}")
    mode=cfg.get("request_mode") or "json_base64"; image_field=cfg.get("image_field") or "image"; prompt_field=cfg.get("prompt_field") or "prompt"
    if mode=="multipart_file":
        data={prompt_field:prompt}
        if cfg.get("model_name"): data["model"]=cfg.get("model_name")
        with Path(image_path).open("rb") as fp:
            r=requests.post(url,headers=headers,files={image_field:(Path(image_path).name,fp,"application/octet-stream")},data=data,timeout=180)
    else:
        body={image_field:base64.b64encode(Path(image_path).read_bytes()).decode("utf-8"),prompt_field:prompt}
        if cfg.get("model_name"): body["model"]=cfg.get("model_name")
        r=requests.post(url,headers=headers,json=body,timeout=180)
    r.raise_for_status()
    try:return r.json()
    except:return {"raw":r.text}


def _trainer_per_class(trainer):
    out=[]
    try:
        metrics=getattr(getattr(trainer,"validator",None),"metrics",None)
        box=getattr(metrics,"box",None); names=getattr(trainer,"names",{}) or getattr(getattr(trainer,"model",None),"names",{}) or {}
        p=list(getattr(box,"p",[]) or []); r=list(getattr(box,"r",[]) or []); ap50=list(getattr(box,"ap50",[]) or [])
        n=max(len(p),len(r),len(ap50))
        for i in range(n):
            nm=names.get(i,str(i)) if isinstance(names,dict) else (names[i] if i<len(names) else str(i))
            out.append({"label":str(nm),"precision":float(p[i]) if i<len(p) else None,"recall":float(r[i]) if i<len(r) else None,"map50":float(ap50[i]) if i<len(ap50) else None})
    except Exception: pass
    return out


def _master_unused_counts(project_dir, labels):
    images=read_json(Path(project_dir)/"images.json",[]); counts={str(x):0 for x in labels}
    for img in images:
        if str(img.get("split") or "unassigned")!="unassigned": continue
        ann=read_json(Path(project_dir)/"annotations"/f"{img.get('id')}.json",{"boxes":[]})
        found={str(b.get("label") or "") for b in ann.get("boxes",[]) if str(b.get("label") or "")}
        for l in counts:
            if l in found: counts[l]+=1
    return counts


def _box_to_yolo_worker(b,w,h):
    try:
        xc=((float(b["x1"])+float(b["x2"]))/2)/w; yc=((float(b["y1"])+float(b["y2"]))/2)/h
        bw=(float(b["x2"])-float(b["x1"]))/w; bh=(float(b["y2"])-float(b["y1"]))/h
        return f"{int(b.get('class_id',0))} {xc:.6f} {yc:.6f} {bw:.6f} {bh:.6f}"
    except:return ""


def _supplement_snapshot(project_dir, data_yaml, target_labels, limit, round_no):
    import yaml
    project_dir=Path(project_dir); base=Path(data_yaml).resolve().parent
    new=base.parent/(base.name+f"_ai{round_no}")
    if new.exists(): shutil.rmtree(new)
    shutil.copytree(base,new)
    dy=new/"data.yaml"; spec=yaml.safe_load(dy.read_text(encoding="utf-8")) or {}; spec["path"]=str(new).replace("\\","/"); dy.write_text(yaml.safe_dump(spec,allow_unicode=True,sort_keys=False),encoding="utf-8")
    images=read_json(project_dir/"images.json",[]); selected=[]
    for img in images:
        if len(selected)>=max(0,int(limit)):break
        if str(img.get("split") or "unassigned")!="unassigned":continue
        ann=read_json(project_dir/"annotations"/f"{img.get('id')}.json",{"boxes":[]}); boxes=ann.get("boxes",[])
        labs={str(b.get("label") or "") for b in boxes}
        if target_labels and not labs.intersection(set(target_labels)):continue
        src=project_dir/"uploads"/str(img.get("stored_name") or "")
        if not src.is_file():continue
        dst=new/"images"/"train"/src.name; dst.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(src,dst)
        lines=[_box_to_yolo_worker(b,float(img.get("width") or 1),float(img.get("height") or 1)) for b in boxes]; lines=[x for x in lines if x]
        lab=new/"labels"/"train"/(src.stem+".txt"); lab.parent.mkdir(parents=True,exist_ok=True); lab.write_text("\n".join(lines),encoding="utf-8")
        img["split"]="train"; img["updated_at"]=now_iso(); selected.append(str(img.get("id")))
    if selected: write_json(project_dir/"images.json",images)
    return str(dy),selected


def _ai_eval_contact_sheet(data_yaml, count, seed, epoch, work_dir):
    """Deterministically sample validation images and make one VLM-friendly contact sheet.
    Ground-truth metrics are still computed by Ultralytics; this sheet only gives the AI visual context.
    """
    from PIL import Image, ImageOps, ImageDraw
    import random
    _, _, files, _ = _stage_validation_source(data_yaml)
    if not files:
        raise RuntimeError("试验集没有可供AI介入分析的图片")
    n=max(1,min(int(count or 1),len(files),24))
    rng=random.Random(int(seed or 0))
    chosen=rng.sample(files,n) if len(files)>n else files[:]
    cols=min(4,max(1,n)); rows=(n+cols-1)//cols; tw,th=240,180
    sheet=Image.new("RGB",(cols*tw,rows*(th+22)),"white")
    draw=ImageDraw.Draw(sheet)
    for i,path in enumerate(chosen):
        with Image.open(path) as im:
            im=im.convert("RGB")
            thumb=ImageOps.contain(im,(tw,th))
            x=(i%cols)*tw+(tw-thumb.width)//2; y=(i//cols)*(th+22)+(th-thumb.height)//2
            sheet.paste(thumb,(x,y))
        draw.text(((i%cols)*tw+5,(i//cols)*(th+22)+th+3),f"{i+1}. {path.name[:28]}",fill=(30,40,55))
    out=Path(work_dir)/f"ai_eval_epoch_{epoch}.jpg"; out.parent.mkdir(parents=True,exist_ok=True); sheet.save(out,quality=88)
    return out,[x.name for x in chosen]


def _run_ai_intervention(cfg, trainer, args, epoch, project_dir):
    per_class=_trainer_per_class(trainer)
    weak=sorted(per_class,key=lambda x:(x.get("recall") if x.get("recall") is not None else 2,x.get("map50") if x.get("map50") is not None else 2))[:3]
    weak_labels=[x["label"] for x in weak if (x.get("recall") is not None and x["recall"]<.8) or (x.get("map50") is not None and x["map50"]<.8)]
    metrics=dict(getattr(trainer,"metrics",{}) or {}); unused=_master_unused_counts(project_dir,weak_labels)
    image,sampled_files=_ai_eval_contact_sheet(args.data,args.ai_eval_samples,args.seed,epoch,Path(project_dir)/"jobs"/args.job_id/"ai_intervention")
    default_prompt=("你是算法训练决策助手。客观指标和人工Ground Truth是最终依据，你不能修改标准答案。\n"
                    "请根据当前训练指标、逐标签表现和未使用训练数据数量，在以下动作中选择一个：continue、supplement_and_retrain、extend_epochs。\n"
                    "若弱标签明显且存在未使用同标签数据，优先 supplement_and_retrain；若指标仍有提升空间但缺少合适补样，选择 extend_epochs；否则 continue。\n"
                    "只返回JSON：{\"action\":\"continue|supplement_and_retrain|extend_epochs\",\"reason\":\"通俗原因\",\"target_labels\":[\"标签\"],\"extra_epochs\":20}。")
    tmpl=str(cfg.get("training_intervention_prompt") or "").strip() or default_prompt
    summary={"epoch":epoch,"total_epochs":args.epochs,"eval_samples":len(sampled_files),"sampled_validation_files":sampled_files,"metrics":metrics,"per_class":per_class,"weak_labels":weak_labels,"unused_labeled_data":unused}
    prompt=tmpl+"\n当前客观数据："+json.dumps(summary,ensure_ascii=False,default=str)
    raw=_call_ai_model(cfg,image,prompt); dec=_json_from_ai_response(raw)
    action=str(dec.get("action") or "continue").strip().lower()
    if action not in {"continue","supplement_and_retrain","extend_epochs"}: action="continue"
    targets=[str(x) for x in (dec.get("target_labels") or weak_labels) if str(x)]
    extra=max(1,min(200,int(dec.get("extra_epochs") or args.ai_extra_epochs or 20)))
    if action=="supplement_and_retrain" and not any(unused.get(x,0)>0 for x in targets): action="extend_epochs"
    return {"epoch":epoch,"action":action,"reason":str(dec.get("reason") or "AI未提供原因"),"target_labels":targets,"extra_epochs":extra,"model_name":cfg.get("name") or cfg.get("model_name") or "AI模型","summary":summary,"raw":dec}


def _stage_split_files(root, source, *, optional=False):
    """Resolve local YAML split directories/lists without escaping the frozen bundle."""
    extensions = {'.jpg', '.jpeg', '.png', '.bmp', '.webp', '.tif', '.tiff', '.dng', '.mpo', '.pfm', '.heic'}
    if source is None:
        return []
    entries = source if isinstance(source, list) else [source]
    files = []
    for entry in entries:
        if not isinstance(entry, str) or not entry.strip():
            raise ValueError('验证来源格式无效')
        path = Path(entry)
        path = (path if path.is_absolute() else root / path).resolve()
        if not path.is_relative_to(root):
            raise ValueError('验证来源超出冻结数据目录')
        if not path.exists() and optional:
            continue
        if path.is_dir():
            candidates = sorted(x for x in path.rglob('*') if x.is_file() and x.suffix.lower() in extensions)
        elif path.is_file() and path.suffix.lower() == '.txt':
            candidates = []
            for line in path.read_text(encoding='utf-8-sig').splitlines():
                if not line.strip():
                    continue
                item = Path(line.strip())
                # Ultralytics resolves ./ relative to the manifest, other entries
                # against the process cwd; reject ambiguous relative spellings.
                if not item.is_absolute() and not line.strip().startswith('./'):
                    raise ValueError('验证清单相对路径必须使用 ./')
                candidates.append(item if item.is_absolute() else path.parent / item)
        else:
            raise ValueError('验证来源不存在或不是目录/清单')
        for candidate in candidates:
            candidate = candidate.resolve()
            if not candidate.is_relative_to(root) or not candidate.is_file() or candidate.suffix.lower() not in extensions:
                raise ValueError('验证清单图片无效或超出冻结数据目录')
            files.append(candidate)
    return sorted(set(files))


def _stage_validation_source(data_yaml, cache=None):
    import hashlib
    import yaml

    data = Path(data_yaml).resolve()
    raw = data.read_bytes()
    spec = yaml.safe_load(raw) or {}
    if not isinstance(spec, dict):
        raise ValueError('验证数据配置无效')
    base = Path(spec.get('path') or '.')
    root = (base if base.is_absolute() else data.parent / base).resolve()
    files = _stage_split_files(root, spec.get('val', 'images/val'))
    if not files:
        raise ValueError('冻结验证集为空')
    forbidden = set()
    for split in ('train', 'test'):
        forbidden.update(_stage_split_files(root, spec.get(split, f'images/{split}'), optional=True))
    if set(files) & forbidden:
        raise ValueError('验证集与训练集/独立Test路径冲突')
    for path in files:
        if any(part.lower() in {'train', 'training', 'test', 'testing'} for part in path.relative_to(root).parts[:-1]):
            raise ValueError('训练/独立Test目录不能作为阶段验证来源')
    def digest(path):
        with path.open('rb') as stream:
            return hashlib.file_digest(stream, 'sha256').hexdigest()
    all_files = sorted(set(files) | forbidden)
    fingerprint = ((str(data), hashlib.sha256(raw).hexdigest()), tuple(
        (str(path), stat.st_dev, stat.st_ino, stat.st_ctime_ns, stat.st_mtime_ns, stat.st_size)
        for path in all_files for stat in (path.stat(),)
    ))
    if cache is not None and cache.get('fingerprint') == fingerprint:
        return root, spec, files, cache['identity']
    digests = {path: digest(path) for path in all_files}
    identities = tuple((str(path), digests[path]) for path in files)
    if {sha for _, sha in identities} & {digests[path] for path in forbidden}:
        raise ValueError('验证集与训练集/独立Test图片SHA冲突')
    after = tuple(
        (str(path), stat.st_dev, stat.st_ino, stat.st_ctime_ns, stat.st_mtime_ns, stat.st_size)
        for path in all_files for stat in (path.stat(),)
    )
    if after != fingerprint[1] or data.read_bytes() != raw:
        raise ValueError('验证来源在身份核验期间发生变化')
    identity = (str(data), hashlib.sha256(raw).hexdigest(), identities,
                tuple((str(path), digests[path]) for path in sorted(forbidden)))
    if cache is not None:
        cache.update(fingerprint=fingerprint, identity=identity)
    return root, spec, files, identity


def _stage_measured_metrics(metrics):
    import math

    measured = {}
    for key, value in (metrics or {}).items():
        try:
            numeric = float(value)
            if math.isfinite(numeric):
                measured[key] = numeric
        except (TypeError, ValueError, OverflowError):
            continue
    return measured


def stage_gate_random_eval(trainer, args, epoch):
    """Evaluate a fixed validation subset; never turn unproven sources into stop evidence."""
    import random
    import yaml

    try:
        cache = getattr(trainer, '_stage_validation_cache', None)
        if cache is None:
            cache = {}
            trainer._stage_validation_cache = cache
        root, spec, files, identity = _stage_validation_source(args.data, cache)
        frozen = getattr(trainer, '_stage_validation_identity', None)
        if frozen is not None and frozen != identity:
            raise ValueError('冻结验证集身份/内容发生变化')
        trainer._stage_validation_identity = identity
    except Exception as error:
        return {}, [], 'invalid_source', str(error)

    names = [path.name for path in files]
    if len(set(names)) != len(names):
        names = [path.relative_to(root).as_posix() for path in files]
    def normal_validation(mode, note):
        # Trainer metrics can only stand for its actual full validation loader.
        try:
            runtime = getattr(trainer, 'data', {}) or {}
            runtime_files = _stage_split_files(root, runtime.get('val'))
            validator_args = getattr(getattr(trainer, 'validator', None), 'args', None)
            if runtime_files != files or getattr(validator_args, 'split', 'val') != 'val':
                raise ValueError('训练器验证来源无法与冻结val对应')
            if getattr(getattr(trainer, 'args', None), 'val', True) is False:
                raise ValueError('训练器当前轮次未启用验证')
            return _stage_measured_metrics(getattr(trainer, 'metrics', {})), names, mode, note
        except Exception as error:
            return {}, [], 'invalid_source', str(error)

    limit = max(0, int(args.val_max_samples or 0))
    if limit <= 0 or limit >= len(files):
        return normal_validation('all', '')
    chosen = random.Random(int(args.seed or 0)).sample(files, limit)
    try:
        save_model = getattr(trainer, 'save_model', None)
        if callable(save_model):
            save_model()
        last = Path(str(getattr(trainer, 'last', '') or ''))
        if not last.is_file():
            last = Path(str(getattr(trainer, 'save_dir', ''))) / 'weights' / 'last.pt'
        if not last.is_file():
            raise ValueError('当前轮次检查点尚未写出')
        work = Path(args.project_dir) / 'jobs' / args.job_id / 'stage_gate'
        work.mkdir(parents=True, exist_ok=True)
        txt = work / f'epoch_{epoch}_val.txt'
        txt.write_text('\n'.join(x.as_posix() for x in chosen), encoding='utf-8')
        base = dict(spec)
        base['path'] = root.as_posix()
        base['val'] = txt.resolve().as_posix()
        temp = work / f'epoch_{epoch}_data.yaml'
        temp.write_text(yaml.safe_dump(base, allow_unicode=True, sort_keys=False), encoding='utf-8')
        from ultralytics import YOLO
        gate_model = YOLO(str(last))
        result = gate_model.val(data=str(temp), split='val', imgsz=int(args.imgsz), device=args.device, verbose=False)
        metrics = _stage_measured_metrics(getattr(result, 'results_dict', {}))
        del gate_model
        sampled = [names[files.index(path)] for path in chosen]
        return metrics, sampled, 'random', ''
    except Exception as error:
        return normal_validation('normal_validation', f'子集评估失败，实际使用完整验证集：{error}')


def _training_phase_percent(completed_epochs, total_epochs, *, phase_start=20.0, phase_end=90.0):
    total = max(1.0, float(total_epochs or 1))
    completed = max(0.0, min(total, float(completed_epochs or 0)))
    start = float(phase_start)
    end = max(start, float(phase_end))
    return round(start + (end - start) * completed / total, 2)


def publish_batch_progress(
    job_file, trainer, requested_total_epochs, completed_batches, total_batches,
    *, phase_start=20.0, phase_end=90.0, epoch_offset=0,
    display_total_epochs=None, item_prefix="",
):
    epoch_index = max(0, int(getattr(trainer, "epoch", 0)))
    phase_current_epoch = epoch_index + 1
    phase_total_epochs = max(
        phase_current_epoch,
        int(getattr(trainer, "epochs", 0) or requested_total_epochs or phase_current_epoch),
    )
    offset = max(0, int(epoch_offset or 0))
    current_epoch = offset + phase_current_epoch
    total_epochs = max(
        current_epoch,
        int(display_total_epochs) if display_total_epochs is not None
        else offset + phase_total_epochs,
    )
    batches = max(1, int(total_batches or 1))
    completed = max(0, min(batches, int(completed_batches or 0)))
    epoch_fraction = epoch_index + completed / batches
    percent = _training_phase_percent(
        epoch_fraction, phase_total_epochs, phase_start=phase_start, phase_end=phase_end,
    )
    prefix = f"{str(item_prefix).strip()} · " if str(item_prefix).strip() else ""
    current_item = (
        f"{prefix}Epoch {current_epoch}/{total_epochs} · Batch {completed}/{batches}"
    )
    update_job(
        job_file,
        current_epoch=current_epoch,
        total_epochs=total_epochs,
        current_batch=completed,
        total_batches=batches,
        progress_percent=percent,
        current_item=current_item,
        message=f"训练中 · {current_item}",
    )
    return percent


def attach_training_time_cap(model, max_train_hours, *, budget=None, clock=None):
    """Stop a YOLO run at a wall-clock cap without letting Ultralytics override Epochs.

    Time is a safety ceiling. Ordinary completion remains controlled by the
    requested Epoch count, early stopping, and the existing quality gate.
    The same budget can be shared by a subsequent AI continuation run.
    """
    if max_train_hours is None:
        return budget
    hours = float(max_train_hours)
    if not math.isfinite(hours) or hours < 0:
        raise ValueError("maximum training time must be a finite non-negative number")
    if hours == 0:  # Compatibility for historical jobs; new submissions reject zero.
        return budget
    clock = clock or time.monotonic
    state = budget if budget is not None else {"started_at": None, "reached": False}
    limit_seconds = hours * 3600.0

    def on_batch_start(_trainer):
        if state.get("started_at") is None:
            state["started_at"] = clock()

    def on_batch_end(trainer):
        started_at = state.get("started_at")
        if started_at is not None and clock() - started_at >= limit_seconds:
            trainer.stop = True
            state["reached"] = True

    model.add_callback("on_train_batch_start", on_batch_start)
    model.add_callback("on_train_batch_end", on_batch_end)
    return state


def attach_training_batch_progress(
    model, job_file, requested_total_epochs, *, min_interval=0.25,
    phase_start=20.0, phase_end=90.0, epoch_offset=0,
    display_total_epochs=None, item_prefix="",
):
    state = {"epoch": None, "completed_batches": 0, "last_write": None}

    def on_train_batch_end(trainer):
        epoch_index = max(0, int(getattr(trainer, "epoch", 0)))
        if state["epoch"] != epoch_index:
            state["epoch"] = epoch_index
            state["completed_batches"] = 0
            state["last_write"] = None
        try:
            total_batches = max(1, len(trainer.train_loader))
        except (TypeError, AttributeError):
            total_batches = 1
        state["completed_batches"] = min(total_batches, state["completed_batches"] + 1)
        now = time.monotonic()
        final_batch = state["completed_batches"] >= total_batches
        last_write = state["last_write"]
        if not final_batch and last_write is not None and now - last_write < max(0.05, float(min_interval)):
            return
        publish_batch_progress(
            job_file, trainer, requested_total_epochs,
            state["completed_batches"], total_batches,
            phase_start=phase_start, phase_end=phase_end,
            epoch_offset=epoch_offset, display_total_epochs=display_total_epochs,
            item_prefix=item_prefix,
        )
        state["last_write"] = now

    model.add_callback("on_train_batch_end", on_train_batch_end)
    return on_train_batch_end


def publish_epoch_progress(job_file, telemetry, trainer, requested_total_epochs):
    telemetry.on_epoch_end(trainer)
    progress = dict(telemetry.latest_epoch or {})
    epoch = int(progress.get("epoch") or (int(getattr(trainer, "epoch", 0)) + 1))
    total = max(epoch, int(progress.get("total_epochs") or requested_total_epochs or epoch))
    percent = _training_phase_percent(epoch, total)
    progress.update(epoch=epoch, total_epochs=total)
    update_job(
        job_file,
        current_epoch=epoch,
        total_epochs=total,
        current_batch=None,
        total_batches=None,
        progress_percent=percent,
        training_progress=progress,
        elapsed_seconds=progress.get("elapsed_seconds"),
        eta_seconds=progress.get("eta_seconds"),
        current_item=f"Epoch {epoch}/{total}",
        message=f"训练中 · Epoch {epoch}/{total}",
    )
    return progress


def publish_ai_continuation_epoch_progress(
    job_file, telemetry, trainer, *, base_completed_epochs, extra_epochs,
):
    base = max(0, int(base_completed_epochs or 0))
    extra = max(1, int(extra_epochs or 1))
    telemetry.on_epoch_end(trainer, epoch_offset=base, phase="ai_continuation")
    progress = dict(telemetry.latest_epoch or {})
    epoch = int(progress.get("epoch") or (base + int(getattr(trainer, "epoch", 0)) + 1))
    phase_epoch = max(1, epoch - base)
    # ``latest_epoch["total_epochs"]`` is the cumulative target the recorder
    # derives from base + this phase's planned epochs, so the phase length is
    # the remainder instead of the whole cumulative number.
    recorded_total = int(progress.get("total_epochs") or 0)
    total = max(epoch, recorded_total, base + extra)
    phase_total = max(phase_epoch, total - base)
    percent = _training_phase_percent(
        phase_epoch, phase_total, phase_start=90.0, phase_end=95.0,
    )
    progress.update(
        phase_epoch=phase_epoch,
        phase_total_epochs=phase_total,
        epoch=epoch,
        total_epochs=total,
    )
    update_job(
        job_file,
        current_epoch=epoch,
        total_epochs=total,
        current_batch=None,
        total_batches=None,
        progress_percent=percent,
        training_progress=progress,
        elapsed_seconds=progress.get("elapsed_seconds"),
        eta_seconds=progress.get("eta_seconds"),
        current_item=f"AI追加训练 · Epoch {epoch}/{total}",
        message=f"AI追加训练 · Epoch {epoch}/{total}",
    )
    return progress


def attach_ai_continuation_callbacks(
    model, job_file, telemetry, *, base_completed_epochs, extra_epochs,
    attach_resource_callbacks,
):
    base = max(0, int(base_completed_epochs or 0))
    extra = max(1, int(extra_epochs or 1))
    total = base + extra

    def on_fit_epoch_end(trainer):
        if telemetry.final_eval_active:
            # Ultralytics final_eval re-enters this callback with a temporarily
            # incremented epoch; it is validation of the saved best model, not a
            # new training epoch. The recorder captures that validation from the
            # completed final_eval itself, so nothing is recorded or published here.
            return None
        return publish_ai_continuation_epoch_progress(
            job_file, telemetry, trainer,
            base_completed_epochs=base, extra_epochs=extra,
        )

    model.add_callback("on_fit_epoch_end", on_fit_epoch_end)
    attach_training_batch_progress(
        model, job_file, extra, phase_start=90.0, phase_end=95.0,
        epoch_offset=base, display_total_epochs=total, item_prefix="AI追加训练",
    )
    attach_resource_callbacks(model)
    return on_fit_epoch_end



def effective_training_patience(requested_patience, requested_epochs, stop_threshold, *, early_stopping_enabled=False):
    """Honor explicit patience only when users opt into early stopping."""
    try:
        requested = max(0, int(requested_patience or 0))
    except (TypeError, ValueError, OverflowError):
        requested = 0
    if early_stopping_enabled:
        return max(1, requested)
    # Ultralytics patience=0 means infinity. A finite epochs+1 sentinel can
    # silently stop time-based runs after the trainer extends its epoch horizon.
    return 0


def decide_training_quality_gate(value, *, metric, stop_threshold, continue_threshold=0.0):
    """Return stage-evaluation truth without allowing low scores to stop training."""
    try:
        numeric = None if value is None else float(value)
    except (TypeError, ValueError, OverflowError):
        numeric = None
    try:
        target = float(stop_threshold or 0)
    except (TypeError, ValueError, OverflowError):
        target = 0.0
    try:
        reference = float(continue_threshold or 0)
    except (TypeError, ValueError, OverflowError):
        reference = 0.0
    if numeric is None:
        return {
            "decision": "unknown",
            "should_stop": False,
            "reason": "",
            "advisory": "",
        }
    if target > 0 and numeric >= target:
        return {
            "decision": "target_reached",
            "should_stop": True,
            "reason": f"{metric} 达到提前完成阈值 {target:.3f}",
            "advisory": "",
        }
    advisory = (
        f"{metric} 低于优化参考线 {reference:.3f}，继续训练至达标或最大 Epoch"
        if reference > 0 and numeric < reference
        else ""
    )
    return {
        "decision": "continue_below_target" if target > 0 else "continue",
        "should_stop": False,
        "reason": "",
        "advisory": advisory,
    }


def derive_training_completion_metadata(
    trainer, *, requested_epochs, completed_epochs, gate_reason, ai_plan=None,
    max_train_hours=None, elapsed_hours=None, time_limit_triggered=False,
):
    """Return durable, user-facing completion truth without guessing from 100% progress."""
    requested = max(0, int(requested_epochs or 0))
    completed = max(0, int(completed_epochs or 0))
    gate = str(gate_reason or "").strip()
    result = {
        "completed_epochs": completed,
        "requested_epochs": requested,
        "training_outcome": "completed",
        "completion_reason": "requested_epochs_completed" if requested and completed >= requested else "completed",
        "early_stopping_reason": None,
        "early_stopping_patience": None,
        "best_epoch": None,
        "completion_message": "训练完成，模型产物校验通过",
    }
    if gate and "达到提前完成阈值" in gate:
        result.update(
            training_outcome="target_reached",
            completion_reason="quality_target_reached",
            completion_message=f"训练提前完成：{gate}，模型产物校验通过",
        )
        return result
    if gate and "低于继续训练阈值" in gate:
        result.update(
            training_outcome="needs_optimization",
            completion_reason="quality_gate_below_continue_threshold",
            completion_message=f"训练提前结束：{gate}，模型产物校验通过",
        )
        return result
    try:
        max_hours = float(max_train_hours) if max_train_hours is not None else None
        elapsed = float(elapsed_hours) if elapsed_hours is not None else None
    except (TypeError, ValueError, OverflowError):
        max_hours = elapsed = None
    if (
        max_hours is not None
        and max_hours > 0
        and elapsed is not None
        and (bool(time_limit_triggered) or elapsed >= max_hours * 0.95)
        and requested > 0
        and completed < requested
    ):
        result.update(
            training_outcome="completed",
            completion_reason="time_limit_reached",
            completion_message=(
                f"训练已达到最大训练时长 {max_hours:g} 小时，"
                "当前模型产物校验通过"
            ),
        )
        return result
    if not (requested > 0 and completed > 0 and completed < requested):
        return result

    # An AI continuation request can intentionally stop one phase before another
    # phase starts. Do not mislabel that transition as Ultralytics patience.
    if ai_plan:
        result.update(
            training_outcome="completed",
            completion_reason="early_stopping",
            completion_message="训练提前完成，模型产物校验通过",
        )
        return result

    stopper = getattr(trainer, "stopper", None) if trainer is not None else None
    try:
        patience = int(float(getattr(stopper, "patience", 0)))
    except (TypeError, ValueError, OverflowError):
        patience = 0
    try:
        best_epoch = int(float(getattr(stopper, "best_epoch", 0)))
    except (TypeError, ValueError, OverflowError):
        best_epoch = 0
    # Ultralytics EarlyStopping stores best_epoch as 1-indexed and stops once
    # completed_epoch - best_epoch reaches patience.
    patience_hit = patience > 0 and best_epoch >= 0 and (completed - best_epoch) >= patience
    if patience_hit:
        result.update(
            training_outcome="early_stopping",
            completion_reason="early_stopping",
            early_stopping_reason="patience",
            early_stopping_patience=patience,
            best_epoch=best_epoch if best_epoch > 0 else None,
            completion_message=(
                f"训练提前完成：连续 {patience} 个 Epoch 无验证指标提升（Early Stopping）"
                + (f"，最佳 Epoch {best_epoch}" if best_epoch > 0 else "")
                + "，模型产物校验通过"
            ),
        )
        return result
    result.update(
        training_outcome="early_stopping",
        completion_reason="early_stopping",
        completion_message="训练提前完成（Early Stopping），模型产物校验通过",
    )
    return result


def resolve_frozen_transfer_plan(plan_path, actual_model, *, receipt_path=""):
    """Load the frozen model-initialization plan for this exact training run.

    The worker never re-derives class relationships: it verifies the plan's own
    digest, that the plan's source checkpoint digest equals the checkpoint this
    run will actually train from, and that a version-inheritance plan carries a
    real source digest. Returns ``(plan, receipt_path)``.
    """
    from platform_core.hard_sample_mining import sha256_file as _file_sha256
    from platform_core.ultralytics_transfer import (
        TransferInitializationError,
        load_plan_file,
    )

    plan = load_plan_file(plan_path)
    source = plan.get("source") or {}
    source_sha = str(source.get("sha256") or "").strip().lower()
    model_path = Path(str(actual_model))
    if str(source.get("kind") or "") == "previous_version" and not source_sha:
        raise TransferInitializationError(
            "TRANSFER_PLAN_SOURCE_IDENTITY_REQUIRED", "版本继承缺少来源权重摘要",
        )
    if source_sha:
        if not model_path.is_file():
            raise TransferInitializationError(
                "TRANSFER_PLAN_SOURCE_MISMATCH", "本次训练权重文件不存在，无法核验迁移计划来源",
            )
        if _file_sha256(model_path) != source_sha:
            raise TransferInitializationError(
                "TRANSFER_PLAN_SOURCE_MISMATCH",
                "冻结迁移计划的来源权重与本次实际训练权重不一致",
            )
    return plan, Path(str(receipt_path or ""))


def reset_initialization_receipt(receipt_path) -> None:
    """Drop any earlier attempt's receipt before this run can publish a new one."""
    path = Path(str(receipt_path or ""))
    if not str(path):
        return
    try:
        path.unlink(missing_ok=True)
    except OSError as error:
        raise RuntimeError(
            f"MODEL_INITIALIZATION_RECEIPT_UNWRITABLE: {error}") from error


def main():
    from platform_core.task_runtime.process_start_gate import wait_for_execution_binding
    wait_for_execution_binding()
    parser = argparse.ArgumentParser()
    parser.add_argument("--project-dir", required=True)
    parser.add_argument("--data", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--epochs", type=int, required=True)
    parser.add_argument("--imgsz", type=int, required=True)
    parser.add_argument("--batch", type=int, required=True)
    parser.add_argument("--device", required=True)
    parser.add_argument("--assigned-device", required=True)
    parser.add_argument("--requested-device", default="auto")
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--execution-attempt", type=int, default=None)
    parser.add_argument("--execution-payload-ref", default="")
    parser.add_argument("--execution-anchor-ref", default="")
    parser.add_argument("--run-name", required=True)
    parser.add_argument("--patience", type=int, default=40)
    parser.add_argument("--early-stopping-enabled", default="false")
    parser.add_argument("--workers", type=int, default=0)
    parser.add_argument("--optimizer", default="auto")
    parser.add_argument("--lr0", type=float, default=0.01)
    parser.add_argument("--lrf", type=float, default=0.01)
    parser.add_argument("--weight-decay", type=float, default=0.0005)
    parser.add_argument("--close-mosaic", type=int, default=10)
    parser.add_argument("--mosaic", type=float, default=1.0)
    parser.add_argument("--cache", default="False")
    parser.add_argument("--resource-strategy", choices=("auto", "manual"), default="auto")
    parser.add_argument("--resource-profile", choices=("balanced", "performance", "stability"), default="performance")
    parser.add_argument("--gpu-policy", choices=("auto", "exclusive"), default="exclusive")
    parser.add_argument("--precision", choices=("auto", "fp16", "bf16", "fp32"), default="auto")
    parser.add_argument("--time", type=float, default=None)
    parser.add_argument("--resource-context", default="")
    parser.add_argument("--resource-resolution", default="")
    parser.add_argument("--metrics-db", default="")
    # Frozen model-initialization plan (MM-TRANSFER) and its verified receipt.
    parser.add_argument("--transfer-plan", default="")
    parser.add_argument("--initialization-receipt", default="")
    parser.add_argument("--single-cls", default="false")
    parser.add_argument("--pretrained", default="true")
    parser.add_argument("--rect", default="false")
    parser.add_argument("--amp", default="true")
    parser.add_argument("--cos-lr", default="false")
    parser.add_argument("--freeze", type=int, default=0)
    parser.add_argument("--momentum", type=float, default=0.937)
    parser.add_argument("--warmup-epochs", type=float, default=3.0)
    parser.add_argument("--save-period", type=int, default=-1)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--deterministic", default="true")
    parser.add_argument("--multi-scale", type=float, default=0.0)
    parser.add_argument("--hsv-h", type=float, default=0.015)
    parser.add_argument("--hsv-s", type=float, default=0.7)
    parser.add_argument("--hsv-v", type=float, default=0.4)
    parser.add_argument("--degrees", type=float, default=0.0)
    parser.add_argument("--translate", type=float, default=0.1)
    parser.add_argument("--scale", type=float, default=0.5)
    parser.add_argument("--shear", type=float, default=0.0)
    parser.add_argument("--perspective", type=float, default=0.0)
    parser.add_argument("--flipud", type=float, default=0.0)
    parser.add_argument("--fliplr", type=float, default=0.5)
    parser.add_argument("--mixup", type=float, default=0.0)
    parser.add_argument("--val-max-samples", type=int, default=0)
    parser.add_argument("--eval-interval", type=int, default=0)
    parser.add_argument("--eval-metric", default="map50")
    parser.add_argument("--continue-threshold", type=float, default=0.0)
    parser.add_argument("--stop-threshold", type=float, default=0.0)
    parser.add_argument("--runtime-stop-policy", default="target_only")
    parser.add_argument("--auto-supplement", default="false")
    parser.add_argument("--supplement-count", type=int, default=0)
    parser.add_argument("--ai-intervention", default="false")
    parser.add_argument("--ai-intervention-epochs", default="")
    parser.add_argument("--ai-config", default="")
    parser.add_argument("--ai-eval-samples", type=int, default=20)
    parser.add_argument("--ai-action-mode", default="auto")
    parser.add_argument("--ai-extra-epochs", type=int, default=20)
    parser.add_argument("--ai-max-rounds", type=int, default=1)
    args = parser.parse_args()
    runtime_stop_policy = str(args.runtime_stop_policy or "target_only").strip().lower()
    if runtime_stop_policy != "target_only":
        raise RuntimeError("TRAINING_STOP_POLICY_UNSUPPORTED: target_only required")

    project_dir = Path(args.project_dir)
    job_file = project_dir / "jobs" / args.job_id / "job.json"
    global EXECUTION_ATTEMPT
    EXECUTION_ATTEMPT = args.execution_attempt
    runs_dir = project_dir / "runs"
    models_dir = project_dir / "models"
    models_dir.mkdir(exist_ok=True)
    update_job(job_file, runtime_stop_policy=runtime_stop_policy, gpu_policy=args.gpu_policy,
               early_stopping_enabled=as_bool(args.early_stopping_enabled))

    pretrained = as_bool(args.pretrained)
    cache_value = parse_cache(args.cache)
    precision = normalize_training_precision(args.precision)
    runtime_precision = precision
    amp_value = ultralytics_amp_value(precision, as_bool(args.amp))

    def recorded_train_params(values):
        return {
            **dict(values),
            "resource_strategy": args.resource_strategy,
            "resource_profile": args.resource_profile,
            "gpu_policy": args.gpu_policy,
            "precision": runtime_precision,
            "resolved_precision": precision,
            "max_train_hours": time_cap_hours,
            "time_limit_policy": "epoch_primary_with_time_cap",
        }

    actual_model = resolve_training_model(args.model, pretrained)
    time_cap_hours = float(args.time) if args.time is not None and float(args.time) > 0 else None
    train_args = {
        "data": args.data,
        "epochs": args.epochs,
        "imgsz": args.imgsz,
        "batch": args.batch,
        "device": args.device,
        "project": str(runs_dir),
        "name": args.run_name,
        "exist_ok": True,
        "patience": effective_training_patience(args.patience, args.epochs, args.stop_threshold,
                                               early_stopping_enabled=as_bool(args.early_stopping_enabled)),
        "workers": args.workers,
        "optimizer": args.optimizer,
        "lr0": args.lr0,
        "lrf": args.lrf,
        "weight_decay": args.weight_decay,
        "close_mosaic": args.close_mosaic,
        "mosaic": args.mosaic,
        "cache": cache_value,
        "single_cls": as_bool(args.single_cls),
        "pretrained": pretrained,
        "rect": as_bool(args.rect),
        "amp": amp_value,
        "cos_lr": as_bool(args.cos_lr),
        "momentum": args.momentum, "warmup_epochs": args.warmup_epochs, "save_period": args.save_period,
        "seed": args.seed, "deterministic": as_bool(args.deterministic), "multi_scale": args.multi_scale,
        "hsv_h": args.hsv_h, "hsv_s": args.hsv_s, "hsv_v": args.hsv_v,
        "degrees": args.degrees, "translate": args.translate, "scale": args.scale, "shear": args.shear,
        "perspective": args.perspective, "flipud": args.flipud, "fliplr": args.fliplr, "mixup": args.mixup,
    }
    # Do not pass the time cap as Ultralytics' "time" argument: it overrides
    # Epochs and makes the training ETA track the user-entered time limit.
    if args.freeze > 0:
        train_args["freeze"] = args.freeze

    publish_startup_stage(
        job_file,
        "worker_python_ready",
        "训练进程已启动",
        20,
        requested_train_params=train_args,
        actual_model=actual_model,
    )
    print(f"[{now_iso()}] 开始训练", flush=True)
    print(f"模型: {actual_model}", flush=True)
    print(f"数据集: {args.data}", flush=True)
    print("请求训练参数（AMP 预检前）:", flush=True)
    print(json.dumps(train_args, ensure_ascii=False, indent=2, default=str), flush=True)

    telemetry = None
    try:
        from platform_core.training_devices import normalize_training_device
        assigned = normalize_training_device(args.assigned_device)
        requested = normalize_training_device(args.requested_device)
        if assigned == "auto" or normalize_training_device(args.device) != assigned:
            raise RuntimeError("GPU_ASSIGNMENT_REQUIRED: concrete matching assigned device required")
        if requested != "auto" and requested != assigned:
            raise RuntimeError("TRAINING_DEVICE_ASSIGNMENT_MISMATCH")
        resource_context = read_json(Path(args.resource_context), {}) if args.resource_context else {}
        gpu_index = int(assigned[5:]) if assigned.startswith("cuda:") else None
        # Bind the physical GPU before importing Torch. Ultralytics uses logical
        # cuda:0 inside a single-GPU visibility mask, including for assigned cuda:N.
        if gpu_index is not None:
            visible = os.environ.get("CUDA_VISIBLE_DEVICES")
            entries = visible.split(",") if visible is not None else []
            physical = resource_context.get("gpu_uuid") or (entries[gpu_index] if entries else str(gpu_index))
            os.environ["CUDA_VISIBLE_DEVICES"] = str(physical)
            args.device = "0"
        else:
            os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
            args.device = "cpu"
        publish_startup_stage(job_file, "loading_frameworks", "加载 PyTorch / Ultralytics", 21)
        import ultralytics
        import torch
        from ultralytics import YOLO
        from platform_core.training_metrics import (
            TrainingMetrics,
            checkpoint_binding,
            read_metrics,
            validate_frozen_gpu_budget,
            validate_frozen_resource_budget,
        )
        # MM-TRANSFER: the frozen plan is the only source of class-transfer truth.
        transfer_plan = None
        transfer_receipt_path = None
        if str(getattr(args, "transfer_plan", "") or "").strip():
            from platform_core.ultralytics_transfer import (
                trainer_class,
                transfer_context,
            )
            transfer_plan, transfer_receipt_path = resolve_frozen_transfer_plan(
                args.transfer_plan,
                actual_model,
                receipt_path=str(getattr(args, "initialization_receipt", "") or "").strip()
                or (job_file.parent / "model-initialization.json"),
            )
            reset_initialization_receipt(transfer_receipt_path)
        publish_startup_stage(job_file, "validating_runtime_device", "校验训练运行设备", 22)
        runtime_device = "cuda:0" if gpu_index is not None else "cpu"
        allocation = torch.empty(1, device=runtime_device)
        props = torch.cuda.get_device_properties(0) if gpu_index is not None else None
        raw_uuid = getattr(props, "uuid", None) if props is not None else None
        gpu_uuid = str(raw_uuid) if raw_uuid is not None else None
        expected_uuid = resource_context.get("gpu_uuid")
        if expected_uuid and gpu_uuid and str(expected_uuid).lower().removeprefix("gpu-") != gpu_uuid.lower().removeprefix("gpu-"):
            raise RuntimeError("GPU_IDENTITY_MISMATCH: training process differs from reserved GPU")
        if gpu_index is not None:
            torch.cuda.synchronize(0)
        evidence = dict(requested_device=requested, assigned_device=assigned, actual_device=assigned,
                        runtime_device=str(allocation.device), gpu_index=gpu_index, gpu_uuid=gpu_uuid,
                        gpu_name=str(props.name) if props is not None else None, pid=os.getpid(),
                        python_executable=sys.executable, torch_version=str(torch.__version__),
                        cuda_version=getattr(torch.version, "cuda", None), validated_at=now_iso())
        del allocation
        publish_startup_stage(job_file, "runtime_device_validated", "训练设备校验完成", 23)
        train_args["device"] = args.device
        update_job(job_file, requested_device=requested, assigned_device=assigned, actual_device=assigned,
                   device_evidence=evidence, ultralytics_version=getattr(ultralytics, "__version__", "unknown"))
        publish_startup_stage(job_file, "loading_model", "加载训练模型", 24)
        # Fail before Ultralytics can silently download a missing official .pt.
        actual_model = require_local_training_weight(
            actual_model, project_dir=project_dir,
            weights_dir=getattr(ultralytics, "SETTINGS", {}).get("weights_dir"),
        )
        model = YOLO(actual_model)
        resolution_path = Path(args.resource_resolution) if args.resource_resolution else job_file.parent / "resolved-resources.json"
        resolved = read_json(resolution_path, {})
        if not (
            isinstance(resolved, dict)
            and int(resolved.get("resolved_batch") or 0) > 0
            and int(resolved.get("resolved_workers") if resolved.get("resolved_workers") is not None else -1) >= 0
        ):
            raise RuntimeError("RESOURCE_PREPARE_REQUIRED: resolved resource contract is missing or invalid")
        expected_precision = normalize_training_precision(
            resolved.get("resolved_precision") or resolved.get("precision") or precision
        )
        if expected_precision != precision:
            raise RuntimeError(
                "RESOURCE_PREPARE_REQUIRED: Trainer precision does not match frozen resource contract"
            )
        prestart_resources = validate_frozen_resource_budget(resolved)
        prestart_gpu = validate_frozen_gpu_budget(
            resolved,
            torch,
            runtime_index=0,
        )
        update_job(
            job_file,
            prestart_resource_validation={
                "validated_at": prestart_resources.get("sampled_at"),
                "memory_source": prestart_resources.get("memory_source"),
                "effective_available_bytes": prestart_resources.get("effective_available_bytes"),
                "cgroup_limit_bytes": prestart_resources.get("cgroup_limit_bytes"),
                "cgroup_current_bytes": prestart_resources.get("cgroup_current_bytes"),
                "required_bytes": resolved.get("host_memory_remaining_required_bytes"),
                "frozen_batch": resolved.get("resolved_batch"),
                "frozen_workers": resolved.get("resolved_workers"),
                "gpu_free_bytes": (prestart_gpu or {}).get("free_bytes"),
                "gpu_total_bytes": (prestart_gpu or {}).get("total_bytes"),
                "gpu_required_bytes": (prestart_gpu or {}).get("required_bytes"),
            },
        )
        publish_startup_stage(job_file, "resources_ready", "使用后台已核验的 Batch / Workers / Precision / Cache", 25)
        train_args.update(batch=resolved["resolved_batch"], workers=resolved["resolved_workers"], cache=resolved["resolved_cache"])
        publish_startup_stage(job_file, "amp_offline_preflight", "检查 Worker 本地 AMP 与 CUDA FP16 能力", 25.5)
        amp_decision = preflight_worker_amp(
            requested_amp=bool(train_args["amp"]), torch=torch, ultralytics=ultralytics,
            train_model=model, project_dir=project_dir,
        )
        train_args["amp"] = bool(amp_decision.enabled)
        runtime_precision = "fp16" if amp_decision.enabled else "fp32"
        fallback_reason = amp_decision.reason if amp_value and not amp_decision.enabled else ""
        user_precision = (read_json(job_file, {}).get("requested_resources") or {}).get("precision") or precision
        update_job(job_file,
                   requested_precision=str(user_precision),
                   amp_preflight=amp_decision.to_dict(),
                   amp_check_method=amp_decision.method,
                   amp_check_result=amp_decision.result,
                   precision_fallback_reason=fallback_reason,
                   resolved_precision=precision,
                   runtime_precision=runtime_precision)
        print(f"[AMP离线预检] 检查方式={amp_decision.method} 结果={amp_decision.result} "
              f"实际精度={runtime_precision} 回退原因={fallback_reason or '-'}", flush=True)
        print("实际训练参数（AMP 预检后）:", flush=True)
        print(json.dumps(recorded_train_params(train_args), ensure_ascii=False, indent=2, default=str), flush=True)
        evidence["effective_args"] = recorded_train_params(train_args)
        update_job(job_file, resolved_resources=resolved, actual_train_params=recorded_train_params(train_args), device_evidence=evidence)
        telemetry = TrainingMetrics(
            args.metrics_db or job_file.parent / "training-metrics.sqlite3",
            resolved,
            gpu_uuid=resource_context.get("gpu_uuid"),
            task_id=read_json(job_file, {}).get("id"),
            attempt=int(getattr(args, "execution_attempt", 0) or 0),
        )
        telemetry.start()
        publish_startup_stage(job_file, "initializing_trainer", "初始化训练器与数据加载器", 26)
        gate_events=[]
        gate_reason=""
        ai_events=[]; ai_plan=None; ai_rounds=0
        ai_enabled=as_bool(args.ai_intervention)
        ai_epochs={int(x) for x in str(args.ai_intervention_epochs or "").split(",") if str(x).strip().isdigit()}
        ai_cfg=read_json(Path(args.ai_config),{}) if ai_enabled and args.ai_config else {}
        def on_fit_epoch_end(trainer):
            nonlocal gate_reason, ai_plan, ai_rounds
            if telemetry.final_eval_active:
                # Final validation of the saved best model: the recorder records
                # it from the completed final_eval itself, so this callback must
                # not publish an epoch or gate on it.
                return
            progress = publish_epoch_progress(job_file, telemetry, trainer, int(args.epochs))
            update_job(job_file, usage_completed_epoch=True)
            epoch = int(progress.get("epoch") or (int(getattr(trainer,"epoch",0))+1))
            if ai_enabled and epoch in ai_epochs and ai_rounds < max(1,int(args.ai_max_rounds or 1)) and ai_cfg:
                try:
                    decision=_run_ai_intervention(ai_cfg,trainer,args,epoch,project_dir)
                    ai_events.append(decision); ai_rounds += 1
                    update_job(job_file, ai_intervention_events=ai_events, ai_intervention_last=decision)
                    print(f"[AI介入] Epoch {epoch}: {decision.get('action')} · {decision.get('reason')}",flush=True)
                    if str(args.ai_action_mode).lower()=="auto" and decision.get("action")=="supplement_and_retrain":
                        ai_plan=decision; trainer.stop=True; return
                    if decision.get("action")=="extend_epochs": ai_plan=decision
                except Exception as ex:
                    ev={"epoch":epoch,"action":"error","reason":str(ex),"model_name":ai_cfg.get("name") or "AI模型"}; ai_events.append(ev); update_job(job_file,ai_intervention_events=ai_events,ai_intervention_last=ev)
                    print(f"[AI介入失败] Epoch {epoch}: {ex}",flush=True)
            interval=max(0,int(args.eval_interval or 0))
            if interval<=0 or (epoch % interval)!=0:
                return
            metrics,sampled_files,sample_mode,sample_note=stage_gate_random_eval(trainer,args,epoch)
            value=metric_value(metrics,args.eval_metric)
            ev={"epoch":epoch,"metric":args.eval_metric,"value":value,"time":now_iso(),"sample_count":len(sampled_files),"sample_mode":sample_mode,"sampled_files":sampled_files[:200]}
            if sample_note: ev["sample_note"]=sample_note
            decision=decide_training_quality_gate(
                value,
                metric=args.eval_metric,
                stop_threshold=args.stop_threshold,
                continue_threshold=args.continue_threshold,
            )
            ev["decision"]=decision["decision"]
            if decision["advisory"]:
                ev["advisory"]=decision["advisory"]
            if decision["should_stop"]:
                gate_reason=decision["reason"]
                trainer.stop=True
            gate_events.append(ev)
            update_job(job_file, gate_events=gate_events, quality_gate_reason=gate_reason)
            print(f"[质量门禁] epoch={epoch} 抽取={len(sampled_files)}张 {args.eval_metric}={value} decision={ev.get('decision','unknown')}",flush=True)
        try:
            model.add_callback("on_fit_epoch_end", on_fit_epoch_end)
        except Exception as cb_err:
            print(f"[WARN] 阶段质量门禁回调未启用: {cb_err}",flush=True)
        def attach_resource_callbacks(target, effective_args=None, *, epoch_offset=0, phase="training"):
            runtime_args = recorded_train_params(effective_args or train_args)
            first_batch_seen = False

            def pretrain_start(_trainer):
                publish_startup_stage(job_file, "initializing_dataloader", "初始化训练数据加载器", 27)

            def verify_runtime(trainer):
                telemetry.bind_trainer(trainer, epoch_offset=epoch_offset, phase=phase)
                update_job(job_file, training_segment_started_at=now_iso())
                runtime_resources = telemetry.on_train_start(trainer)
                if str(trainer.device) != runtime_device:
                    raise RuntimeError(f"TRAINING_DEVICE_RUNTIME_MISMATCH: expected={runtime_device}; actual={trainer.device}")
                effective_precision = verify_effective_training_precision(
                    runtime_precision, getattr(trainer, "amp", False)
                )
                runtime_resources = {
                    **runtime_resources,
                    "actual_device": assigned,
                    "actual_batch": runtime_resources["runtime_batch"],
                    "actual_workers": runtime_resources["runtime_workers"],
                    "actual_cache": runtime_resources["runtime_cache"],
                    "actual_precision": effective_precision,
                }
                runtime_args["batch"] = runtime_resources["runtime_batch"]
                runtime_args["workers"] = runtime_resources["runtime_workers"]
                runtime_args["cache"] = runtime_resources["runtime_cache"]
                runtime_args["amp"] = bool(getattr(trainer, "amp", False))
                runtime_args["effective_precision"] = effective_precision
                evidence.update(
                    runtime_device=str(trainer.device),
                    effective_precision=effective_precision,
                    runtime_resources=dict(runtime_resources),
                    effective_args=dict(runtime_args),
                )
                publish_startup_stage(
                    job_file,
                    "trainer_ready",
                    "训练器初始化完成，等待首个 Batch",
                    28,
                    actual_device=assigned,
                    device_evidence=evidence,
                    resolved_resources=resolved,
                    runtime_resources=runtime_resources,
                    actual_train_params=runtime_args,
                )

            def first_batch(_trainer):
                nonlocal first_batch_seen
                if first_batch_seen:
                    return
                first_batch_seen = True
                publish_startup_stage(
                    job_file,
                    "first_batch",
                    "首个 Batch 已开始",
                    29,
                    training_started=True,
                    first_batch_at=now_iso(),
                )

            target.add_callback("on_pretrain_routine_start", pretrain_start)
            target.add_callback("on_train_start", verify_runtime)
            target.add_callback("on_train_batch_start", first_batch)
            target.add_callback("on_train_epoch_start", telemetry.on_epoch_start)
            target.add_callback('on_val_end', lambda _validator: update_job(job_file, usage_validation_observed=True))
        attach_resource_callbacks(model)
        attach_training_batch_progress(model, job_file, int(args.epochs))
        time_cap_state = attach_training_time_cap(model, time_cap_hours)
        training_start_monotonic = time.monotonic()
        try:
            evidence["effective_args"] = recorded_train_params(train_args)
            update_job(
                job_file,
                device_evidence=evidence,
                actual_train_params=recorded_train_params(train_args),
            )
            with scoped_worker_amp_check(amp_decision):
                if transfer_plan is None:
                    train_result = model.train(**train_args)
                else:
                    def _record_initialization(receipt, _path=transfer_receipt_path):
                        # Real evidence, written as soon as the model exists.
                        _path.parent.mkdir(parents=True, exist_ok=True)
                        scratch = _path.with_suffix(".tmp")
                        scratch.write_text(json.dumps(receipt, ensure_ascii=False,
                                                      sort_keys=True, indent=2), encoding="utf-8")
                        os.replace(scratch, _path)
                        update_job(job_file, model_initialization={
                            "status": receipt.get("status"),
                            "plan_digest": receipt.get("plan_digest"),
                            "resolved_strategy": receipt.get("resolved_strategy"),
                            "actual_strategy": receipt.get("actual_strategy"),
                            "source_kind": receipt.get("source_kind"),
                            "source_nc": receipt.get("source_nc"),
                            "target_nc": receipt.get("target_nc"),
                            "mapped_class_count": sum(
                                1 for row in receipt.get("class_results") or ()
                                if row.get("status") == "mapped"),
                            "generic_copied_tensor_count": (
                                receipt.get("generic_transfer") or {}).get("copied_tensor_count"),
                            "verification": receipt.get("verification"),
                            "receipt_ref": str(_path.name),
                        })
                        publish_startup_stage(
                            job_file, "model_initialized", "完成并核验模型类别权重初始化", 25.8)

                    if str(transfer_plan.get("resolved_strategy")) == "scratch":
                        train_args["pretrained"] = False
                    else:
                        # A managed plan always needs the source checkpoint: an
                        # independent pretrained=False would strip the very
                        # weights this frozen plan was accepted to initialize from.
                        train_args["pretrained"] = True
                    with transfer_context(
                        plan=transfer_plan, task_id=str(args.job_id),
                        on_receipt=_record_initialization,
                        execution_attempt=getattr(args, "execution_attempt", None),
                    ):
                        train_result = model.train(trainer=trainer_class(), **train_args)
            update_job(job_file, training_segment_finished_at=now_iso())
        except Exception as train_error:
            is_oom = (
                isinstance(train_error, torch.cuda.OutOfMemoryError)
                or "cuda out of memory" in str(train_error).lower()
                or "runtime changed batch; explicit worker retry required" in str(train_error).lower()
            )
            if is_oom:
                telemetry.oom = True
                raise RuntimeError(
                    "RESOURCE_RUNTIME_OOM: frozen resolved resource contract "
                    f"batch={train_args['batch']} did not fit the assigned GPU at runtime; "
                    "the Trainer will not mutate Batch/Workers after startup"
                ) from train_error
            raise
        first_run_dir=runs_dir/args.run_name
        archived_phase = "training"
        if not (time_cap_state or {}).get("reached") and ai_plan and str(args.ai_action_mode).lower()=="auto" and ai_plan.get("action") in {"supplement_and_retrain","extend_epochs"}:
            first_last=first_run_dir/"weights"/"last.pt"; first_best=first_run_dir/"weights"/"best.pt"
            resume_model=first_last if first_last.is_file() else first_best
            if resume_model.is_file():
                next_data=args.data; supplemented=[]
                if ai_plan.get("action")=="supplement_and_retrain":
                    next_data,supplemented=_supplement_snapshot(project_dir,args.data,ai_plan.get("target_labels") or [],max(1,int(args.supplement_count or 50)),ai_rounds)
                extra=max(1,int(ai_plan.get("extra_epochs") or args.ai_extra_epochs or 20))
                current_job=read_json(job_file,{})
                base_completed_epochs=max(0,int(current_job.get("current_epoch") or 0))
                cumulative_total_epochs=base_completed_epochs+extra
                phase={"action":ai_plan.get("action"),"reason":ai_plan.get("reason"),"target_labels":ai_plan.get("target_labels") or [],"supplemented_image_ids":supplemented,"extra_epochs":extra,"base_completed_epochs":base_completed_epochs,"total_epochs":cumulative_total_epochs,"data_yaml":next_data,"started_at":now_iso()}
                update_job(job_file,ai_continuation=phase,progress_percent=max(90.0,float(current_job.get("progress_percent") or 0.0)),current_epoch=base_completed_epochs,total_epochs=cumulative_total_epochs,current_batch=None,total_batches=None,current_item=f"AI追加训练准备 · Epoch {base_completed_epochs}/{cumulative_total_epochs}",message="AI建议已执行，进入追加训练")
                print(f"[AI执行] {phase['action']} · 追加 {extra} 轮 · 补充数据 {len(supplemented)} 张",flush=True)
                cont_args=dict(train_args);cont_args.update({"data":next_data,"epochs":extra,"name":args.run_name+f"_ai{ai_rounds}","project":str(runs_dir),"exist_ok":True})
                model=YOLO(str(resume_model))
                attach_ai_continuation_callbacks(model,job_file,telemetry,base_completed_epochs=base_completed_epochs,extra_epochs=extra,attach_resource_callbacks=lambda target: attach_resource_callbacks(target,cont_args,epoch_offset=base_completed_epochs,phase="ai_continuation"))
                attach_training_time_cap(model, time_cap_hours, budget=time_cap_state)
                with scoped_worker_amp_check(amp_decision):
                    train_result=model.train(**cont_args)
                update_job(job_file, training_segment_finished_at=now_iso())
                phase["finished_at"]=now_iso()
                archived_phase = "ai_continuation"
                update_job(job_file,ai_continuation=phase,progress_percent=95.0,current_epoch=cumulative_total_epochs,total_epochs=cumulative_total_epochs,current_batch=None,total_batches=None,current_item="AI追加训练完成，正在校验模型产物",message="AI追加训练完成，正在校验模型产物")
        run_dir = Path(getattr(model.trainer,"save_dir",runs_dir/args.run_name))
        best = run_dir / "weights" / "best.pt"
        last = run_dir / "weights" / "last.pt"
        copied = []
        verified = []
        for src, suffix in [(best, "best"), (last, "last")]:
            if not src.exists():
                continue
            dst = models_dir / f"{args.run_name}_{suffix}.pt"
            shutil.copy2(src, dst)
            copied.append(str(dst))
            # A file existing is not enough: load it back with Ultralytics to catch truncated/corrupt weights.
            try:
                YOLO(str(dst))
                verified.append(str(dst))
                print(f"模型产物校验通过: {dst}", flush=True)
            except Exception as verify_error:
                print(f"[WARN] 模型产物无法重新加载: {dst}: {verify_error}", flush=True)

        if not copied:
            raise RuntimeError("训练进程结束，但没有找到 best.pt 或 last.pt；请查看上方 Ultralytics 日志。")
        if not verified:
            raise RuntimeError("训练产生了权重文件，但权重无法重新加载，产物不可交付。")
        best_path = next((path for path in verified if Path(path).stem.endswith("_best")), "")
        last_path = next((path for path in verified if Path(path).stem.endswith("_last")), "")

        # Bind each archived weight to the checkpoint the recorder actually saw.
        # The archive is the final segment's own best.pt (or last.pt when no best
        # was produced); a base-phase historical best may be a different file and
        # must never be presented as this archive's identity.
        # The recorder thread may be writing its summary while the archive is
        # bound; a transient read must not turn real checkpoint evidence into
        # "unrecorded".
        telemetry_summary = {}
        for _attempt in range(3):
            try:
                telemetry_summary = read_metrics(telemetry.path)
            except Exception:
                telemetry_summary = {}
            if telemetry_summary.get("latest_epoch") or telemetry_summary.get("checkpoint_history"):
                break
            time.sleep(0.2)

        def _archived_weight(src, role):
            binding = checkpoint_binding(src, telemetry_summary, role=role) if src.is_file() else {"identity": "missing"}
            binding.update(
                role=role,
                file_name=src.name,
                size_bytes=int(src.stat().st_size) if src.is_file() else None,
                archived_run=Path(run_dir).name,
            )
            if not binding.get("phase"):
                # last.pt has no per-save history; its phase is the archived segment.
                binding["phase"] = archived_phase
            return binding

        def _checkpoint_view(row):
            return {key: row.get(key) for key in (
                "epoch", "local_epoch", "phase", "attempt", "fitness",
                "size_bytes", "mtime_ns", "recorded_at", "accepted_as_best",
            ) if key in row} if isinstance(row, dict) else {}

        def _validation_view(row):
            if not isinstance(row, dict):
                return {}
            checkpoint = row.get("checkpoint") if isinstance(row.get("checkpoint"), dict) else {}
            return {
                "phase": row.get("phase"),
                "attempt": row.get("attempt"),
                "metrics": row.get("metrics") or {},
                "at": row.get("at"),
                "checkpoint": {key: checkpoint.get(key) for key in (
                    "size_bytes", "mtime_ns", "fitness", "phase", "attempt",
                    "checkpoint_epoch", "checkpoint_fitness", "derived_from_epoch",
                    "rewritten_by_final_eval",
                ) if key in checkpoint},
            }

        model_archive = {
            "selection_rule": "final_segment_best_else_last",
            "archived_phase": archived_phase,
            "archived_run": Path(run_dir).name,
            "best": _archived_weight(best, "best"),
            "last": _archived_weight(last, "last"),
            # Shown separately: the run's historical highest metric is not the
            # formal metric of the delivered checkpoint.
            "history_best": {
                "epoch": telemetry_summary.get("best_epoch"),
                "phase": telemetry_summary.get("best_epoch_phase"),
                "fitness": telemetry_summary.get("best_epoch_fitness"),
                "basis": "training_history",
            },
            "phase_checkpoints": [
                _checkpoint_view(row)
                for row in (telemetry_summary.get("checkpoint_history") or ())
                if isinstance(row, dict)
            ][-20:],
            "final_validations": [
                _validation_view(row)
                for row in (telemetry_summary.get("final_validations") or ())
                if isinstance(row, dict)
            ][-10:],
        }

        training_report={"generated_at":now_iso(),"gate_events":gate_events,"quality_gate_reason":gate_reason,"metrics":{},"per_class":[],"weak_labels":[],"test_metrics":{},"test_result":{"status":"not_requested","metrics":{}},"ai_intervention_events":ai_events,"model_archive":model_archive}
        try:
            best_model=YOLO(verified[0])
            val_metrics=best_model.val(data=args.data, split="val", imgsz=int(args.imgsz), device=args.device, verbose=False)
            training_report.update(build_report_from_metrics(val_metrics,getattr(best_model,"names",None)))
            # The validation above ran on the archived primary file. It may only
            # be labelled "best metrics" when that file really is the best weight.
            if best_path and verified and str(verified[0]) == str(best_path):
                training_report["best_metrics"] = dict(training_report.get("metrics") or {})
                training_report["metrics_basis"] = "archived_best_checkpoint_validation"
            else:
                training_report["metrics_basis"] = "archived_last_checkpoint_validation"
            try:
                import yaml
                from platform_core.training_evaluation import (
                    FORMAL_BLIND_EVALUATION_MIN_IMGSZ, evaluate_blind_detection,
                )
                # The formal blind benchmark never runs below its documented inference
                # floor: a small training size is raised for the Test inference instead
                # of failing an already successful training.
                blind_imgsz = max(int(args.imgsz), FORMAL_BLIND_EVALUATION_MIN_IMGSZ)

                runtime_spec=yaml.safe_load(Path(args.data).read_text(encoding="utf-8")) or {}
                dataset_root=Path(str(runtime_spec.get("path") or "."))
                if not dataset_root.is_absolute():
                    dataset_root=(Path(args.data).resolve().parent/dataset_root).resolve()
                else:
                    dataset_root=dataset_root.resolve()
                test_images_dir=dataset_root/"images"/"test"
                hidden_ground_truth_dir=dataset_root.parent/"evaluation"/"ground_truth"/"test"
                from platform_core.training_material_usage import assert_frozen_formal_test
                current_job=read_json(job_file,{})
                assert_frozen_formal_test(project_dir, args.job_id,
                    str(current_job.get('snapshot_id') or ''),
                    execution_attempt=args.execution_attempt,
                    execution_payload_ref=args.execution_payload_ref,
                    execution_anchor_ref=args.execution_anchor_ref)
                update_job(
                    job_file,
                    progress_percent=max(96.0,float(current_job.get("progress_percent") or 0.0)),
                    current_item="独立评测集盲测",
                    message="训练完成，正在对无标注试验图片执行盲测",
                )

                test_inference_started=False

                def blind_predict(image_path):
                    nonlocal test_inference_started
                    if not test_inference_started:
                        # Persist before first blind inference. A failed or
                        # cancelled partial Test must not lose its exposure
                        # merely because final metrics were never produced.
                        update_job(job_file, usage_test_observed=True)
                        test_inference_started=True
                    results=best_model.predict(
                        source=str(image_path),
                        imgsz=blind_imgsz,
                        conf=0.001,
                        iou=0.7,
                        device=args.device,
                        verbose=False,
                    )
                    result=results[0] if results else None
                    rows=[]
                    if result is not None and getattr(result,"boxes",None) is not None:
                        boxes=result.boxes
                        xyxy=boxes.xyxy.detach().cpu().tolist()
                        classes=boxes.cls.detach().cpu().tolist()
                        confidences=boxes.conf.detach().cpu().tolist()
                        rows=[
                            {
                                "class_id":int(class_id),
                                "confidence":float(confidence),
                                "box":list(map(float,box)),
                            }
                            for box,class_id,confidence in zip(xyxy,classes,confidences)
                        ]
                    return rows

                blind_result=evaluate_blind_detection(
                    test_images_dir,
                    hidden_ground_truth_dir,
                    blind_predict,
                    names=getattr(best_model,"names",None),
                )
                if blind_result.get("status") == "succeeded":
                    blind_result["protocol"].update({
                        "predict_imgsz": int(blind_imgsz),
                        "predict_conf": 0.001,
                        "predict_nms_iou": 0.7,
                    })
                training_report["test_metrics"]=blind_result.get("metrics") or {}
                training_report["test_result"]=blind_result
                training_report["test_per_class"]=blind_result.get("per_class") or []
                training_report["test_protocol"]=blind_result.get("protocol") or {}
            except Exception as te:
                training_report["test_note"]="独立评测集盲测失败："+str(te)
                training_report["test_result"]={
                    "status":"failed",
                    "metrics":{},
                    "error":str(te),
                    "protocol":{"mode":"blind_image_only_inference_then_hidden_ground_truth_scoring"},
                }
        except Exception as ve:
            training_report["validation_error"]=str(ve)
            training_report["test_result"]={"status":"failed","metrics":{},"error":"验证阶段失败，未执行最终试验集评估："+str(ve)}
        try:
            analysis_limit=int(args.val_max_samples) if int(args.val_max_samples or 0)>0 else 200
            sampling_info = {}
            training_report["error_samples"]=analyze_detection_errors(best_model,args.data,args.device,max_images=min(500,analysis_limit),sampling_info=sampling_info)
            training_report["error_analysis_sampling"] = sampling_info
            training_report["error_sample_count"]=len([x for x in training_report["error_samples"] if not x.get("analysis_error")])
        except Exception as ae:
            training_report["error_analysis_error"]=str(ae)
        current_job=read_json(job_file,{})
        try:
            completed_epochs=int(current_job.get("current_epoch") or (int(getattr(getattr(model,"trainer",None),"epoch",-1))+1))
        except Exception:
            completed_epochs=0
        try:
            requested_epochs=int(current_job.get("total_epochs") or args.epochs or completed_epochs)
        except Exception:
            requested_epochs=completed_epochs
        completion=derive_training_completion_metadata(
            getattr(model,"trainer",None),
            requested_epochs=requested_epochs,
            completed_epochs=completed_epochs,
            gate_reason=gate_reason,
            ai_plan=ai_plan,
            max_train_hours=time_cap_hours,
            elapsed_hours=(
                time.monotonic() - ((time_cap_state or {}).get("started_at") or training_start_monotonic)
            ) / 3600.0,
            time_limit_triggered=bool((time_cap_state or {}).get("reached")),
        )
        training_report["completion"]={k:v for k,v in completion.items() if k != "completion_message"}
        update_job(
            job_file,
            status="done",
            message=completion["completion_message"],
            run_dir=str(run_dir),
            models=copied,
            verified_models=verified,
            best_path=best_path,
            last_path=last_path,
            artifact_verified=True,
            training_report=training_report,
            training_outcome=completion["training_outcome"],
            completion_reason=completion["completion_reason"],
            early_stopping_reason=completion["early_stopping_reason"],
            early_stopping_patience=completion["early_stopping_patience"],
            best_epoch=completion["best_epoch"],
            completed_epochs=completion["completed_epochs"],
            requested_epochs=completion["requested_epochs"],
            progress_percent=100,
            finished_at=now_iso(),
        )
        print(f"[{now_iso()}] 训练完成", flush=True)
        for m in copied:
            print(f"模型已保存: {m}", flush=True)
    except Exception as e:
        print("训练失败：", e, flush=True)
        traceback.print_exc()
        update_job(
            job_file,
            status="failed",
            message=f"训练失败：{e}",
            artifact_verified=False,
            finished_at=now_iso(),
            **training_failure_metadata(job_file, e),
        )
        sys.exit(1)
    finally:
        if telemetry is not None:
            telemetry.close()


if __name__ == "__main__":
    main()
