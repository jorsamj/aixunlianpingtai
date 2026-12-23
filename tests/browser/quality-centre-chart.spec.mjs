import {test,expect} from '@playwright/test';
import {writeFileSync} from 'node:fs';

function bmp(width,height,rgb){
 const rowBytes=Math.ceil(width*3/4)*4, pixelBytes=rowBytes*height, buffer=Buffer.alloc(54+pixelBytes);
 buffer.write('BM',0,'ascii');buffer.writeUInt32LE(buffer.length,2);buffer.writeUInt32LE(54,10);buffer.writeUInt32LE(40,14);
 buffer.writeInt32LE(width,18);buffer.writeInt32LE(height,22);buffer.writeUInt16LE(1,26);buffer.writeUInt16LE(24,28);buffer.writeUInt32LE(pixelBytes,34);
 for(let y=0;y<height;y+=1)for(let x=0;x<width;x+=1){const offset=54+y*rowBytes+x*3;buffer[offset]=rgb[2];buffer[offset+1]=rgb[1];buffer[offset+2]=rgb[0]}
 return buffer;
}

test('quality centre renders real QualityAnalysisService scores, explanations and label coverage',async({page,request},info)=>{
 test.setTimeout(90_000);
 const projectResponse=await request.post('/api/projects',{data:{name:`质量真实图表-${Date.now()}`,description:'isolated real quality analysis',labels:[
  {code:'person',display_name:'人员',color:'#ef4444'},{code:'vehicle',display_name:'车辆',color:'#3b82f6'},{code:'smoke',display_name:'烟雾',color:'#64748b'},
 ]}});
 expect(projectResponse.ok(),await projectResponse.text()).toBeTruthy();
 const project=await projectResponse.json();
 const files=[['quality-real-1.bmp',[60,115,175]],['quality-real-2.bmp',[170,100,60]],['quality-real-3.bmp',[70,150,90]],['quality-real-4.bmp',[120,90,165]]];
 const uploaded=[];
 for(const [name,color] of files){
  const response=await request.post(`/api/projects/${project.id}/images`,{multipart:{dataset_id:'default',files:{name,mimeType:'image/bmp',buffer:bmp(720,540,color)}}});
  expect(response.ok(),await response.text()).toBeTruthy();
  const result=await response.json();expect(result.uploaded_count).toBe(1);uploaded.push(result.uploaded[0]);
 }
 const boxesByImage=[
  [{class_id:0,label:'person',x1:40,y1:30,x2:240,y2:190}],
  [{class_id:0,label:'person',x1:50,y1:40,x2:230,y2:200},{class_id:1,label:'vehicle',x1:280,y1:180,x2:560,y2:420}],
  [{class_id:1,label:'vehicle',x1:100,y1:120,x2:420,y2:380}],
  [],
 ];
 for(const [index,image] of uploaded.entries()){
  if(!boxesByImage[index].length)continue;
  const seeded=await request.post(`/api/projects/${project.id}/annotations/${image.id}`,{data:{boxes:boxesByImage[index],annotation_state:'annotated',expected_version:image.annotation_version,source_content_sha256:image.content_sha256}});
  expect(seeded.ok(),await seeded.text()).toBeTruthy();
 }
 await page.setViewportSize({width:1440,height:900});
 await page.goto(`/app/#/projects/${project.id}/quality?tab=issues&quality_status=all`);
 await expect(page.getByRole('row').filter({hasText:files[0][0]})).toBeVisible();
 await expect(page.getByRole('row').filter({hasText:files[3][0]})).toBeVisible();
 await page.screenshot({path:info.outputPath('quality-real-chart-before-1440x900.png'),animations:'disabled'});
 const responsePromise=page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname===`/api/v44/projects/${project.id}/data-quality`);
 await page.getByRole('button',{name:'检查本页素材',exact:true}).click();
 const response=await responsePromise;
 expect(response.ok()).toBeTruthy();
 const packet=await response.json();
 expect(packet.ok).toBe(true);
 const quality=packet.quality;
 expect(quality.images).toBe(4);
 expect(quality.overall_score).toEqual(expect.any(Number));
 expect(quality.label_images).toEqual({person:2,vehicle:2,smoke:0});
 expect(quality.suggestions.length).toBeGreaterThan(0);
 const sent=response.request().postDataJSON();
 expect([...sent.image_ids].sort()).toEqual(uploaded.map(image=>image.id).sort());
 expect(sent.max_samples).toBe(4);
 const result=page.getByRole('region',{name:'本页质量检查结果'});
 await expect(result).toBeVisible();
 await expect(result).toContainText('请求 4 张 · 服务端实际返回 4 张');
 await expect(result.locator('.quality-overall')).toContainText(`${quality.overall_score.toFixed(1)} / 100`);
 const chart=result.locator('.scores');
 await expect(chart.locator('canvas')).toBeVisible();
 const box=await chart.boundingBox();
 expect(box?.width).toBeGreaterThan(300);expect(box?.height).toBe(220);
 const dimensionNames={annotation_completeness:'标注完整度',box_validity:'标注有效性',label_balance:'标签均衡度',duplicate_control:'重复控制',resolution_quality:'分辨率质量',split_coverage:'划分完整度'};
 const chartValues=JSON.parse(await chart.getAttribute('data-chart-values')||'[]');
 expect(chartValues).toEqual(quality.radar.map(item=>({label:dimensionNames[item.key],value:item.score})));
 for(const item of quality.radar){
  await expect(result).toContainText(item.explanation);
  await expect(chart).toHaveAttribute('aria-label',new RegExp(`${dimensionNames[item.key]}`));
 }
 for(const item of quality.radar){
  const value=item.score.toFixed(1);
  await expect(chart).toHaveAttribute('aria-label',new RegExp(`${dimensionNames[item.key]} ${value.replace('.', '\\.')}`));
 }
 for(const [label,count] of Object.entries(quality.label_images)){
  const row=result.locator('.el-table__row').filter({hasText:label});
  await expect(row).toContainText(String(count));
  await expect(row).toContainText(`${(count/quality.images*100).toFixed(1)}%`);
 }
 await expect(result).toContainText(quality.suggestions[0]);
 await expect(result).not.toContainText(/计算时间|检查时间|服务端时间/);
 await page.screenshot({path:info.outputPath('quality-real-chart-success-1440x900.png'),animations:'disabled'});
 writeFileSync(info.outputPath('quality-real-service-observations.json'),JSON.stringify({project:project.id,image_ids:sent.image_ids,max_samples:sent.max_samples,request_count:1,real_quality:quality,chartValues,chartBox:box},null,2));
});
