// Native conversion task projections. Every field below already exists on the
// existing v39 conversion API; this file only describes those responses and
// never becomes a second conversion/admission owner.
export type ConversionFact = string | number | boolean | null | undefined;

export interface ConversionAdvancedField {
  key: string;
  label: string;
  type: 'number' | 'text' | 'checkbox' | string;
  default?: ConversionFact;
  locked?: boolean;
}

export interface ConversionTemplate {
  id: string;
  name: string;
  adapter: string;
  version?: number;
  implemented?: boolean;
  default_precision?: string;
  advanced_fields?: ConversionAdvancedField[];
}

export interface ConversionCatalogVendor {
  id: string;
  name: string;
  template_id: string;
  enabled?: boolean;
}

export interface ConversionCatalogChip {
  id: string;
  vendor_id: string;
  name: string;
  code?: string;
  sdk_code?: string;
  enabled?: boolean;
  constraint_id?: string;
}

export interface ConversionChipCapabilityResource {
  resource_id?: string;
  resource_name?: string;
  ready?: boolean;
  allowed_precisions?: string[];
  status?: string;
  status_label?: string;
  detection_state?: string;
  last_checked_at?: string;
  errors?: string[];
  message?: string;
}

export interface ConversionChipCapability {
  sdk_ready?: boolean;
  status?: string;
  status_label?: string;
  allowed_precisions?: string[];
  errors?: string[];
  resources?: ConversionChipCapabilityResource[];
  constraint_id?: string;
}

export interface ConversionCscCapability {
  target?: string;
  capability?: string;
  presets?: string[];
  input_formats?: string[];
  modes?: string[];
  embedded_supported?: boolean;
  execution_location?: string;
  device_observed?: string;
  board_verification?: string;
}

export interface ConversionCatalog {
  ok?: boolean;
  vendors: ConversionCatalogVendor[];
  chips: ConversionCatalogChip[];
  templates: ConversionTemplate[];
  revision?: unknown;
  chip_capabilities?: Record<string, ConversionChipCapability>;
  csc_capabilities_by_target?: Record<string, ConversionCscCapability>;
  constraint_ids?: string[];
}

export interface DeployResourceDetection {
  state?: string;
  checked_at?: string;
  reason?: string;
  error?: string;
  run_id?: string;
}

export interface DeployResource {
  id: string;
  config_revision?: string;
  name?: string;
  kind?: string;
  mode?: string;
  status?: string;
  targets?: string[];
  supported_chips?: string[];
  supported_precisions?: string[];
  detected_soc_versions?: string[];
  remote_health?: {tools?: {soc_versions?: string[]};soc_versions?: string[]};
  chip_capabilities?: Record<string, string[] | {precisions?: string[]}>;
  precision_capabilities?: Record<string, string[] | {precisions?: string[]}>;
  detection?: DeployResourceDetection | null;
  message?: string;
  solution?: string;
  error_code?: string;
  cambricon_probe?: Record<string, unknown>;
  execution_identity?: Record<string, unknown>;
  compatibility_matrix?: {schema?: string; items?: Array<Record<string, unknown>>};
  version?: string;
  builtin?: boolean;
  base_url?: string;
  has_api_key?: boolean;
  python_path?: string;
  ultralytics_python?: string;
  paddledet_dir?: string;
  paddle2onnx_path?: string;
  tool_root?: string;
  trtexec_path?: string;
  atc_path?: string;
  env_script?: string;
  remark?: string;
  last_checked_at?: string;
  agent_nodes?: {
    node_id?:string;display_name?:string;build_id?:string;capability?:string;
    supported_chips?:string[];supported_precisions?:string[];sdk_version?:string;
    chip_capabilities?:Record<string,{precisions?:string[]}|string[]>;
  }[];
}

export interface ConversionSource {
  id: string;
  kind?: string;
  name?: string;
  label?: string;
  path?: string;
  type?: string;
  framework?: string;
  size_mb?: number;
  job_id?: string;
  algorithm_id?: string;
  algorithm_name?: string;
  version_id?: string;
  version_name?: string;
  is_current_version?: boolean;
  source_origin?: string;
  model_source?: string;
  model_source_label?: string;
  publication_status?: string;
  artifact_status?: string;
  qualification_status?: string;
  blocked_code?: string;
  blocked_message?: string;
  blocked_action?: string;
}

export interface ConversionSourceCatalog {
  items: ConversionSource[];
  blocked: ConversionSource[];
}

export interface ConversionChipOption {
  id: string;
  name: string;
  enabled?: boolean;
  status?: string;
  status_label?: string;
  reason?: string;
}

export interface ConversionContractResult {
  ready: boolean;
  status: string;
  errors?: string[];
  params?: Record<string, unknown>;
  parameter_sources?: Record<string, string>;
  chip_options?: ConversionChipOption[];
  template?: ConversionTemplate;
  allowed_precisions?: string[];
  precision_adjusted?: boolean;
  precision_adjustment_reason?: string;
  calibration_required?: boolean;
  csc_capabilities?: ConversionCscCapability;
  resource_detection?: DeployResourceDetection;
  source_input_shapes?: number[][];
  source_metadata?: Record<string, unknown>;
}

export interface ConversionJobRequest {
  source_id: string;
  target: string;
  resource_id: string;
  params: Record<string, unknown>;
  dataset_id?: string;
  calibration_split?: string;
  calibration_count?: number;
  request_id?: string;
  sophon_quality_confirmation?: Record<string, unknown>;
}

export interface SophonRiskContinuation {
  schema?: string;
  job_id?: string;
  attempt?: number;
  algorithm_id?: string;
  version_id?: string;
  chip?: string;
  precision?: string;
  sdk_version?: string;
  available?: boolean;
  status?: string;
  reasons?: string[];
  risk?: {
    compiler_output_mapping?: string;
    tpu_ir_mapping?: string;
    candidate_names?: string[];
    not_executed?: Array<{stage?: string; check?: string; reason?: string}>;
    differences?: SophonNumericDifference[];
    unfinished_verifications?: string[];
  };
  artifact?: {name?: string; sha256?: string; size_bytes?: number} | null;
  labels?: string[];
  confirmation?: {confirmation_id?: string; confirmed_by?: string; confirmed_at?: string} | null;
  archive?: {status?: string; manifest_name?: string; error?: string; manifest?: Record<string, unknown>};
  registration?: {
    status?: string; artifact_id?: string; download_url?: string; error?: string;
    artifact?: {artifact_id?: string; file_name?: string; sha256?: string; size_bytes?: number; target?: string; chip_code?: string; storage_status?: string};
  };
  download?: {status?: string; url?: string};
  send?: {
    status?: string; target?: string; external_weight_id?: string;
    external_algo_version_id?: string; error_code?: string; error?: string;
  };
}

export interface SophonQualityContinuation {
  schema?: string;
  available?: boolean;
  action?: string;
  original_job_id?: string;
  decision_id?: string;
  decision_status?: string | null;
  existing_job_id?: string | null;
  reason_code?: string;
  reason?: string;
  solution?: string;
  scope?: string;
  risk_notice?: string;
  hardware_verified?: boolean;
  formal_activation_eligible?: boolean;
  exception?: {
    schema?: string;
    category?: string;
    stage?: string;
    sample_id?: string;
    output_name?: string;
    metric?: string;
    details?: Record<string, unknown>;
    failed_tensor?: string;
    official_transform_status?: string;
    official_tolerance?: string;
    sdk_version?: string;
    original_error_code?: string;
    original_message?: string;
    failure_digest?: string;
    preserved_failure?: boolean;
    hardware_verified?: boolean;
    formal_activation_eligible?: boolean;
    identity?: Record<string, unknown>;
  };
  checkpoint?: {
    kind?: string;
    sha256?: string;
    size_bytes?: number;
    attempt?: number;
    identity_sha256?: string;
    onnx?: string | null;
  };
}

export interface SophonNumericDifference {
  schema?: string;
  category?: string;
  status?: string;
  metric?: string;
  message?: string;
  stage?: string;
  sample_id?: string;
  output_name?: string;
  verification?: string;
  actual?: number | null;
  reference_threshold?: number | null;
  details?: Record<string, unknown>;
  checks?: Record<string, string>;
  input?: { name?: string; sha256?: string; size_bytes?: number } | null;
  output?: { name?: string; sha256?: string; size_bytes?: number } | null;
}

export interface SophonNumericQualityWarning {
  schema?: string;
  status?: string;
  summary?: string;
  conversion_continues?: boolean;
  numeric_verification?: string;
  hardware_verified?: boolean;
  formal_activation_eligible?: boolean;
  official?: {
    transform_status?: string;
    exit_code?: number | null;
    tolerance?: string;
    failed_tensors?: string[];
    original_compared?: number | null;
  };
  sdk_version?: string;
  attempt?: number;
  source_identity?: Record<string, unknown>;
  checkpoint_identity_sha256?: string;
  contract_sha256?: string;
  differences?: SophonNumericDifference[];
  unexecuted_checks?: string[];
  unfinished_verifications?: string[];
  samples?: { id?: string; status?: string; checks?: Record<string, string> }[];
}

export interface SophonCandidateProjection {
  schema?: string;
  status?: string;
  terminal_status?: string;
  compiler_status?: string;
  artifact_integrity?: string;
  structure_status?: string;
  numeric_status?: string;
  hardware_status?: string;
  compiler_numeric_status?: string;
  official_transform_status?: string;
  chip?: string;
  precision?: string;
  attempt?: number;
  source_identity?: Record<string, unknown>;
  checkpoint_identity_sha256?: string;
  artifact?: { name?: string; sha256?: string; size_bytes?: number };
  onnx?: { name?: string; sha256?: string; size_bytes?: number };
  inspection?: string;
  quality_warning?: SophonNumericQualityWarning;
  formal_activation_eligible?: boolean;
  hardware_verified?: boolean;
  unfinished_verifications?: string[];
}

export interface SophonQualityContinuationJobRef {
  decision_id?: string;
  action?: string;
  original_job_id?: string;
  original_attempt?: number;
  failure_digest?: string;
  checkpoint_sha256?: string;
  checkpoint_identity_sha256?: string;
  original_failure_preserved?: boolean;
}

export interface SophonQualityContinuationIntent {
  requestId: string;
  originalJobId: string;
  attempt: number;
  failureDigest: string;
  checkpointSha256: string;
  decisionId: string;
  sourceId: string;
  resourceId: string;
}

export type SophonRecoveryMode = 'onnx' | 'bmodel' | 'diagnostic';
export interface SophonRecoveryIntent {
  requestId: string;
  mode: SophonRecoveryMode;
  jobId: string;
  sourceId: string;
  sourceSha256: string;
  resourceId: string;
  binding: string;
  sampleDigests: string[];
}

export interface ConversionJobOutput {
  name?: string;
  path?: string;
  rel?: string;
  size_bytes?: number;
  size_mb?: number;
  sha256?: string;
  validation_status?: string;
}

export interface ConversionDeliveryArtifact {
  artifact_id?: string;
  target?: string;
  file_name?: string;
  sha256?: string;
  formal_activation_eligible?: boolean;
  present_as_formal_activation?: boolean;
  delivery_presentation?: string;
  hardware_acceptance?: string;
  present_as_hardware_accepted?: boolean;
  attachment_delivery_allowed?: boolean;
  numeric_status_alone_is_sufficient?: boolean;
  code?: string;
  reasons?: string[];
}

export interface ConversionUnregisteredOutput {
  name?: string;
  rel?: string;
  sha256?: string;
  archive_download_allowed?: boolean;
  delivery_presentation?: string;
  formal_activation_eligible?: boolean;
  hardware_acceptance?: string;
}

// Read-only delivery/quality projection computed by the backend on every job
// read (app.py `_conversion_delivery_quality_projection`). Absent fields are
// rendered as NOT_VERIFIED, never as a pass.
export interface ConversionDeliveryQuality {
  schema?: string;
  conversion_job_id?: string;
  project_id?: string;
  dry_run?: boolean;
  device_calls?: boolean;
  external_platform_calls?: boolean;
  numeric_status_alone_is_sufficient?: boolean;
  hardware_verified?: boolean;
  hardware_acceptance?: string;
  present_as_hardware_accepted?: boolean;
  archive_download_allowed?: boolean;
  attachment_delivery_allowed?: boolean;
  formal_activation_eligible?: boolean;
  present_as_formal_activation?: boolean;
  delivery_presentation?: string;
  artifacts?: ConversionDeliveryArtifact[];
  unregistered_outputs?: ConversionUnregisteredOutput[];
  reasons?: string[];
}

export interface ConversionNumericValidation {
  verification_id?: string;
  request_verification_id?: string;
  status?: string;
  verdict?: string;
  raw_verdict?: string;
  detection_status?: string;
  sample_count?: number;
  protocol?: string;
  hardware_verified?: boolean;
  ground_truth_used?: boolean;
  completed_at?: string;
  result_ref?: string;
  evidence_ref?: string;
  content_digest?: string;
  identity_digest?: string;
  identity_status?: string;
  binding_status?: string;
  stale_reason?: string;
  error?: string;
  summary?: Record<string, unknown>;
  parameters?: Record<string, unknown>;
  sample_set?: Record<string, unknown>;
  identity?: Record<string, unknown>;
}

export interface ConversionNumericHistoryEntry {
  id: string;
  conversion_job_id: string;
  created_at?: string;
  task: {task_id:string; project_id:string; kind:string; status?:string; phase?:string; error?:string};
  result: ConversionNumericValidation | null;
}

// One conversion job exactly as `GET /api/v39/projects/{p}/deploy/jobs/{id}`
// returns it, including the read-only `delivery_quality` projection.
export interface ConversionJobDetail {
  id: string;
  request_id?: string;
  project_id?: string;
  source_id?: string;
  source_name?: string;
  target?: string;
  target_name?: string;
  status?: string;
  stage?: string;
  progress?: number;
  message?: string;
  error?: string;
  error_code?: string;
  solution?: string;
  task_id?: string;
  task_status?: string;
  durable_status?: string;
  cancel_requested?: boolean;
  worker_id?: string;
  resource_id?: string;
  resource?: { id?: string; name?: string; kind?: string; mode?: string };
  dataset_id?: string;
  calibration_split?: string;
  params?: Record<string, unknown>;
  requested_params?: Record<string, unknown>;
  sophon_resume?: Array<'onnx' | 'bmodel'>;
  sophon_diagnostic_available?: boolean;
  sophon_quality_continuation?: SophonQualityContinuation;
  sophon_risk_continuation?: SophonRiskContinuation;
  sophon_quality_warning?: SophonNumericQualityWarning;
  numeric_quality_warning?: SophonNumericQualityWarning;
  sophon_candidate?: SophonCandidateProjection;
  quality_continuation?: SophonQualityContinuationJobRef;
  source_trace?: Record<string, unknown>;
  source_meta?: Record<string, unknown>;
  outputs?: ConversionJobOutput[];
  conversion_status?: string;
  validation_status?: string;
  runtime_verified?: boolean;
  hardware_verified?: boolean;
  hardware_verification?: Record<string, unknown>;
  numeric_status?: string;
  publication_status?: string;
  numeric_validation?: ConversionNumericValidation;
  manifest_path?: string;
  manifest_digest?: string;
  manifest_integrity?: Record<string, unknown>;
  source_sha256_recheck?: string;
  execution_evidence?: Record<string, unknown>;
  created_at?: string;
  updated_at?: string;
  started_at?: string;
  finished_at?: string;
  delivery_quality?: ConversionDeliveryQuality;
  [key: string]: unknown;
}
