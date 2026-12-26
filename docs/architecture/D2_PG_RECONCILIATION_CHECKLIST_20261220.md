# D2 PostgreSQL 隔离对账清单（2026-12-20）

## 证据范围与边界

- **实现基线**：D1 产品委托修复 `1e96329b2`，guard 修正 `2f28e6251`；默认正式存储仍是 SQLite，未切正式 Provider/Picker，未改 U5/任务库/schema/DSN/准入。
- **本批读取的真实 hosted 证据 SHA**：`68d7a9b72312eb4d062d9f14c28fec019f618251`。之后 `c43f71d533bc1309407f5c5069242a54f05cc6fc` 两 Workflow 均再次 success（Algorithm run `50590770636`；Storage Cache run `50590770670`）。最终新 SHA 的 CI 在集中推送后另报，不把老 SHA 绿灯外推。
- **Algorithm PostgreSQL Runtime**：run `50577291274`，Job `156062415555` success；artifact `17346127696`（`postgres-contracts.xml` + `provider-boundary.xml`），日志聚合 `tests=89 failures=0 skipped=0`。服务日志证明 PostgreSQL 16.16、数据库 `changlian_test`。
- **Storage Cache Governance**：run `50577291251`，Job `156062415440` `storage-source-postgres` success。只有 `storage-source-postgres.xml` 被上传为 artifact `17345981735`；其余 U3 XML 在 job 内用于 “skip/fail/missing” 断言并打印聚合值，未上传 artifact，证据位置是 Job 日志的 JUnit 聚合段。
- 这是读取既有真实 PG 16 隔离 CI/JUnit 与断言，不新增本地生产库测试、不切 Provider、没有改测试让它通过。

## 1. U1 算法/版本

| 类别 | 实际执行与算据 | 核对内容 |
|---|---|---|
| 真实 PG 合同 | 4+32+2+18 个显式 `def`，含参数化/用例实例 JUnit `60 passed`，无 skip/fail（`postgres-contracts.xml`，artifact `17346127696`） | shadow 导入幂等/冲突/reconcile，canonical 顺序与关系，非 idle 可重复读；PG 导入/版本/指针；SQLiteStore/PostgreSQL 读写一致、per-algorithm revision parity；CAS同 pointer predicate 与矩阵；retirement tombstone/租约/cross-version 拒绝/旧回写 fence。 |
| Provider boundary/parity | 24+5=29 passed（`provider-boundary.xml`） | SQLite 默认不变；provider 解析未知值 fail；PG 选择必须 DSN+admission；旧 SQLite 在 cutover后拒绝；malformed/stale admission/cutover unresolved fail-closed；未移植操作拒绝；快照 row shapes/revision parity。 |

**直接跨 SQLite/PG 对账的断言/用例（不是单端）**：
- `test_read_and_write_parity_with_sqlite_store`、`test_per_algorithm_revision_parity_and_bulk_preservation`：读写、版本与批量保留 parity。
- `test_report_proves_ids_counts_associations_json_null_and_digest`：核对 IDs/counts/associations/JSON null/digest 的报告。
- `test_both_stores_gate_on_the_same_pointer_predicate`、`test_postgres_pointer_cas_matrix`：双存储同 pointer CAS 门槛。
- `test_snapshot_row_shapes_match_the_postgres_export`、`test_legacy_snapshot_only_compares_the_initial_revision`：快照形状/ revision 对账。
- `test_sqlite_is_the_default_provider_and_delegates_unchanged`、`test_normalized_content_digest_is_engine_independent` 等 provider 语义校验。

**单端/不构成跨库集合证明**：`test_real_postgres_shadow_import_idempotency_conflict_and_reconcile` 的 PG 侧 import 验证、PG schema migration/cleanup ledger/attachments、schema/cutover/rollback/SIGKILL recovery 类仍是 PG 单端合同（和隔离 SQLite 场景分别验证，不冒称逐 ID 对账）。错误项目隔离由 `test_real_postgres_first_import_concurrency_and_project_isolation` 覆盖。

## 2. U2 存储源

- `storage-source-postgres.xml`：**22 passed, skipped=0 failures=0**（artifact `17345981735`）。
- 实际跨端对账候选：`test_storage_source_owner_contract`（owner 行合同）、`test_migration_export_import_is_idempotent_and_reconciles`（导出/导入同源行对账，拒绝漂移）、`test_reverse_cutover_imports_post_cutover_create_update_delete`、`test_reverse_cutover_refuses_a_sqlite_row_newer_than_postgres`（反向切回的新增/变更/删除行与冲突）。
- 单端 PG 合同：`test_fenced_cutover_blocks_writes_and_recovers`、`test_admission_refuses_a_changed_source_and_unknown_states`、`test_sigkill_before_commit_keeps_the_marker_and_never_publishes`、另外两项 SIGKILL、各 `interrupted_reverse...`/`abort...` recovery、`test_finish_refuses_a_marker_from_another_operation`、`test_full_cycle_second_forward_interruption_is_recoverable` 等。它们证明 PG/本地 marker 与回滚状态，不是 SQLite/PG 两倍集合同行对账。
- 缺准入/变更/未知状态、错 operation marker、不可用 recovery 条件由上述命名断言覆盖；没有将“未单列 provider unavailable 的 U2 用例”写成已证明。

## 3. U3 素材 / GT / 负样本 / Picker / 冻结

- **P0 shadow（57 passed）** `u3-p0-postgres.xml`：`test_shadow_export_import_reconcile`、`test_full_snapshot_reflects_source_deletions`、`test_owner_revision_regression_is_refused_and_audited`、`test_same_revision_with_different_content_is_refused`、`test_snapshot_identity_is_deterministic_and_matches_the_export`、`test_projects_keep_independent_identity_and_ledgers`、`test_import_rolls_back_completely_on_an_integrity_failure`、schema upgrade/reject malformed 等。具体比较的是 shadow 导入/导出业务行、revision/identity/digest、删除、缺口与回滚；“PG 单端 schema/结构 tamper”与“双端 reconcile”按用例名区分。
- **U3-A material owner（4 passed）** `u3-a-material-owner-postgres.xml`：owner CRUD/查询、changed/deleting material admission、lifecycle fence、cleaned filtered member 集；多为 PG 单端 owner 合同，其中 filtered member 集由同名 fixture 的 oracle 断言核对，不是自动等于 SQLite 全量对账。
- **U3-B annotation owner（2 passed）** `u3-b-annotation-owner-postgres.xml`：formal GT CAS/digest/labels/remove、并发首写唯一赢家；PG 单端。
- **U3-B/C business owners（14 passed）** `u3-bc-business-postgres.xml`：negative pool categories/members/candidates, category/member concurrency, deleted material refused, restricted identity aliases/Project isolation, consume_many/fingerprint oracle; picker filter/page API/joint switch；其中带 oracle/同角色/过滤输出用例作双端或 oracle 核对，restricted identity/project isolation 等是 PG 业务合同。
- **U3 P1 picker read（41 passed）** `u3-p1-postgres.xml`：直接命名的双端一致断言包括 `test_base_filters_match_the_sqlite_baseline`、`test_label_and_formal_gt_filters_match_the_baseline`、`test_negative_pool_filters_match_the_baseline`、`test_page_and_cursor_pagination_match_the_baseline`、`test_owner_equivalence_fails_closed`、`test_pool_lifecycle_payload_variants_match_sqlite`、`test_filter_normalisation_and_date_errors_match`、`test_selection_reference_api_matches_sqlite_and_postgres`等；覆盖集合过滤结果、IDs、Role/计数、状态、page/cursor、确认负样本/正式GT/负池/历史/Target pool/retired、冻结引用和摘要边界。其余 `test_project_identity_binding_prevents_cross_project_reads`、`test_invalid_or_stale_cursors_are_refused`、`test_stale_and_non_ready_snapshots_are_refused`、`test_legacy_references_are_reported_as_unproven`、owner structural fail-closed 等为已有 PG 单端拒绝合同。
- **U3 P2 business read（36 passed）** `u3-p2-postgres.xml`：`test_history_policies_match_the_owner_and_sqlite_pickers`、`test_sample_roles_reuse_the_existing_classifier`、`test_candidate_sets_and_selection_digest_are_equivalent`、`test_roles_match_the_original_role_page`、`test_selection_reference_api_matches_sqlite_and_postgres`、`test_selection_reference_api_matches_confirmed_negative_role`、`test_formal_selection_reference_matches_sqlite_and_postgres`、`test_frozen_selection_reference_matches_the_business_set`、`test_selection_reference_api_matches_retired_material` 等；核对 Roles/counts、候选 IDs 集、selection digest、冻结引用成员集、SQLite/PG 可训练/历史/退役保护。`test_confirmation_receipt_validation_is_strict`、cursor/history reject、bounded batches 等是单端业务合同。
- **U3 P3 incremental sync（15 passed）** `u3-p3-b2-postgres.xml`：覆盖 material batch cursor、digest conflict/sequence gap 不 advance、annotation/confirmation event 顺序、negative pool/project isolation、failure rollback、publish_ready alignment、b4 evidence identity matches full snapshot、cursor/evidence 不回归、同步 runner disabled by default 等。它是 PG 候选投影合同，不是正式写入 Owner/Picker 切换或 SQLite/PG 完整集合同摘要证明。
- **冻结/隔离/规模补充**：`tests/api/test_training_request.py::test_full_input_freeze_12_pg_handler_run` 在真实 PG 12 图 handler passed；`tests/integration/test_u3_pg_history_isolation.py` passed；2k rows smoke passed（`test_postgres_picker_and_training_input_scale`，`MC_U3_SCALE_COUNT=2000`）。**20k/30k/200k matrix Job `u3-scale-postgres` 在实际 `68d` run 被 skipped，本批未启动/未补跑；不冒称这些规模或生产 cutover 通过。**

## 4. 拒绝语义与缺口

- 错项目：U1 shadow 导入隔离、U3 P1 `test_project_identity_binding_prevents_cross_project_reads`、U3 负池 restricted identity/project isolation、P2 central task/cross-project guard。
- 缺准入/错误 DSN/未知或过期 revision：U1 provider boundary `test_postgresql_selection_requires_dsn_and_admission`、stale SQLite/cutover unresolved 等；U2 `test_admission_refuses_a_changed_source_and_unknown_states`；U3 P1 stale/non-ready snapshots refused。
- Provider 不可用/未移植操作：U1 `test_postgres_provider_declares_and_fails_closed_on_unported_operations`、owner equivalence fail-closed；本轮未找到一条单独以“PG service unavailable”命名的 U3/U2 跨端对账用例，该具体场景 **NOT_VERIFIED**，不编造。
- 本轮未新增小夹具/产品代码；现有真实 PG JUnit/工作流已覆盖原 D2 可执行范围。生产 SQLite 权威、正式 PG Picker、U5/正式数据保持原状；20k/30k/200k及 cutover 未执行。

## 5. 本轮实际执行用例全集（从测试函数名读取）

以下列表用于审核“实际执行了哪些用例”；参数化实例数以 JUnit 聚合为准（显式函数名数与 JUnit 数可能因参数化不同）。
### U1_PG裁剪四条真服务合同（60 passed）

- `tests/integration/test_algorithm_shadow_postgres.py`

  - `test_real_postgres_shadow_import_idempotency_conflict_and_reconcile`, `test_real_postgres_canonical_order_and_analysis_relations`, `test_real_postgres_non_idle_read_requires_repeatable_read`, `test_real_postgres_first_import_concurrency_and_project_isolation`

- `tests/integration/test_algorithm_migration_postgres.py`

  - `test_schema_init_is_explicit_versioned_and_idempotent`, `test_import_is_idempotent_resumable_and_refuses_unsafe_overwrites`, `test_report_proves_ids_counts_associations_json_null_and_digest`, `test_read_and_write_parity_with_sqlite_store`, `test_per_algorithm_revision_parity_and_bulk_preservation`, `test_cutover_admission_gates_single_writer_and_stale_sqlite`, `test_concurrent_imports_never_admit_two_writers`, `test_cli_entry_points_run_the_full_cutover_cycle`, `test_rollback_requires_matching_evidence_and_restores_sqlite`, `test_all_seven_presentations_answer_real_business_queries`, `test_maintenance_window_blocks_both_writers_until_it_settles`, `test_recovery_refuses_a_source_that_moved_after_the_freeze`, `test_recovery_never_replays_a_completed_final_import`, `test_library_map50_skips_hostile_candidates_without_failing`, `test_import_tool_cannot_bypass_the_authoritative_owner`, `test_rollback_with_an_empty_project_is_authorised_at_revision_zero`, `test_recovery_finishes_a_switching_crash_with_local_record_lost`, `test_resume_reports_unfinished_window_without_clearing_it`, `test_rollback_blocks_postgres_and_refuses_after_new_writes`, `test_recovery_publishes_a_marker_that_never_reached_postgres`, `test_recovery_republishes_a_missing_local_admission`, `test_recovery_clears_only_its_own_settled_marker`, `test_cleanup_ledger_is_served_by_the_postgres_repository`, `test_v2_snapshot_roundtrip_preserves_the_cleanup_ledger`, `test_v1_cannot_overwrite_v2_and_the_upgrade_is_legal`, `test_v2_snapshot_rejects_tampered_identity_and_absent_evidence`, `test_cleanup_ledger_idempotent_update_does_not_move_the_revision`, `test_empty_v2_project_keeps_its_downgrade_protection`, `test_target_only_completed_receipt_cannot_be_dropped`, `test_v2_restore_rebuilds_the_ledger_and_keeps_the_barrier`, `test_v2_restore_is_atomic_when_a_write_fails`, `test_attach_version_make_current_false_preserves_pg_pointer`

- `tests/integration/test_algorithm_cas_postgres.py`

  - `test_both_stores_gate_on_the_same_pointer_predicate`, `test_postgres_pointer_cas_matrix`

- `tests/integration/test_retirement_postgres.py`

  - `test_prepare_commits_gate_and_retiring_tombstone`, `test_one_unresolved_retirement_per_algorithm`, `test_active_reservation_blocks_prepare`, `test_reservation_expiry_needs_real_expiry_and_rotates_ownership`, `test_advance_requires_a_live_fenced_lease_and_legal_stage`, `test_tombstone_survives_the_terminal_state`, `test_retirement_guard_uses_postgres_despite_conflicting_sqlite_state`, `test_advance_rejects_unprepared_admission_and_send_rearm`, `test_postgres_prepared_rejects_a_cross_version_target`, `test_confirmed_preflight_service_creates_prepared_on_postgres`, `test_retirement_cache_weight_query_counts_only_matching_other_versions`, `test_retirement_preflight_distinguishes_postgres_download_authorization_from_expiry`, `test_normal_reservation_completion_requires_token_and_proof`, `test_expired_reservation_cannot_be_completed_by_its_old_token`, `test_version_scoped_postgres_completion_checks_issued_evidence`, `test_admitted_postgres_effect_rechecks_live_lease_and_refuses_duplicate_send`, `test_cutover_admission_refuses_retirement_state`, `test_external_weight_resync_fences_older_postgres_writeback`

### U1 provider boundary/parity（29 passed）

- `tests/unit/test_algorithm_provider_boundary.py`

  - `test_sqlite_is_the_default_provider_and_delegates_unchanged`, `test_provider_resolution_is_explicit_and_unknown_values_fail`, `test_postgresql_selection_requires_dsn_and_admission`, `test_stale_sqlite_after_cutover_is_refused_unless_explicitly_allowed`, `test_malformed_admission_record_is_refused`, `test_postgres_provider_declares_and_fails_closed_on_unported_operations`, `test_business_callers_embed_no_dialect_specific_sql`, `test_normalized_content_digest_is_engine_independent`, `test_report_accepts_identical_target_and_flags_each_regression`, `test_report_flags_object_reference_types_and_unknown_fields`, `test_credential_material_is_never_exported`, `test_schema_migrations_are_monotonic_and_checksummed`, `test_postgres_write_requires_an_admission_and_locks_the_cutover_row`, `test_postgres_write_verifies_admission_inside_the_same_transaction`, `test_postgres_write_refuses_a_stale_generation_or_an_unresolved_transition`, `test_long_lived_sqlite_repository_stops_writing_after_cutover`, `test_unresolved_cutover_transition_blocks_both_providers`, `test_sqlite_attach_readers_refuse_a_postgres_admitted_project`, `test_history_evidence_pages_are_bounded_and_deterministic`, `test_history_evidence_fails_closed_for_a_postgres_owned_project`, `test_reference_projection_refuses_instead_of_reporting_no_reference`, `test_training_usage_freshness_uses_the_algorithm_provider`, `test_reference_scan_refuses_a_history_change_between_pages`, `test_reference_scan_refuses_when_no_revision_can_prove_stability`

- `tests/unit/test_algorithm_snapshot_revision_parity.py`

  - `test_snapshot_row_shapes_match_the_postgres_export`, `test_algorithm_revision_is_part_of_the_snapshot_content`, `test_legacy_snapshot_only_compares_the_initial_revision`, `test_snapshot_export_refuses_unlisted_retirement_state`, `test_v3_snapshot_carries_the_retirement_domain`

### U2 Storage Source（22 passed）

- `tests/integration/test_storage_source_postgres.py`

  - `test_storage_source_owner_contract`, `test_migration_export_import_is_idempotent_and_reconciles`, `test_fenced_cutover_blocks_writes_and_recovers`, `test_admission_refuses_a_changed_source_and_unknown_states`, `test_switch_lock_identity_is_shared_by_writers_and_cutover`, `test_admit_cannot_pass_an_uncommitted_repository_write`, `test_postgres_commit_precedes_the_local_admission`, `test_import_failure_before_commit_rolls_back_and_releases_the_marker`, `test_exception_after_commit_before_record_is_recovered_by_abort`, `test_exception_after_record_is_recovered_by_finish_cutover`, `test_sigkill_before_commit_keeps_the_marker_and_never_publishes`, `test_sigkill_after_commit_before_record_recovers_with_abort`, `test_sigkill_after_record_before_marker_is_finished`, `test_reverse_cutover_imports_post_cutover_create_update_delete`, `test_reverse_cutover_refuses_a_sqlite_row_newer_than_postgres`, `test_interrupted_reverse_cutover_after_durable_publish_is_finished`, `test_interrupted_reverse_cutover_before_publish_restores_postgres`, `test_abort_of_a_frozen_rollback_needs_the_connection`, `test_finish_refuses_a_marker_from_another_operation`, `test_finish_rollback_requires_the_rollback_identity_chain`, `test_abort_phase_and_duplicate_rules`, `test_full_cycle_second_forward_interruption_is_recoverable`

### U3 P0 shadow/upgrade（57 passed）

- `tests/integration/test_u3_material_gt_postgres.py`

  - `test_shadow_export_import_reconcile`, `test_import_rolls_back_completely_on_an_integrity_failure`, `test_full_snapshot_reflects_source_deletions`, `test_schema_checksum_is_stable`, `test_evidence_tables_import_independently_and_survive_partial_deletes`, `test_pool_constraints_match_the_sqlite_contract`, `test_owner_missing_required_fields_is_refused`, `test_target_snapshot_is_one_repeatable_read`, `test_evidence_absent_and_empty_tables_are_distinct`, `test_evidence_metadata_error_fails_closed_instead_of_retaining`, `test_legacy_json_projection_comes_from_the_annotation_owner`, `test_pending_import_refuses_snapshot_missing_an_evidence_table`, `test_pending_import_rejects_a_missing_negative_pool_revision`, `test_pending_import_keeps_retained_evidence_for_an_absent_source_table`, `test_pending_import_rejects_invalid_evidence_state_shapes`, `test_evidence_namespace_is_enforced_for_every_import_mode`, `test_replaying_an_applied_full_snapshot_changes_no_business_row`, `test_owner_revision_regression_is_refused_and_audited`, `test_same_revision_with_different_content_is_refused`, `test_a_snapshot_that_does_not_match_its_own_identity_is_refused`, `test_failed_import_rolls_back_rows_cursors_state_and_ledger`, `test_projects_keep_independent_identity_and_ledgers`, `test_incremental_apply_marks_the_published_state_stale`, `test_task_negative_confirmation_projection_matches_the_owner_receipts`, `test_malformed_confirmation_evidence_fails_closed_and_rolls_back`, `test_snapshot_identity_is_deterministic_and_matches_the_export`, `test_confirmation_generation_counts_insert_update_and_delete`, `test_stale_confirmation_snapshot_is_refused_without_touching_the_projection`, `test_same_count_with_new_receipt_content_is_still_protected`, `test_confirmation_write_waits_for_the_lifecycle_fence`, `test_material_evidence_generation_protects_no_revision_evidence`, `test_full_import_rejects_an_unproven_snapshot_before_any_write`, `test_resealed_evidence_without_a_new_generation_is_refused`, `test_structure_change_rejects_the_pre_change_snapshot`, `test_recreated_table_newer_evidence_rejects_older_snapshots`, `test_absent_retains_and_empty_clears_across_structure_changes`, `test_annotation_structure_change_keeps_confirmation_projection_consistent`, `test_import_refuses_an_uncertified_structure_change`, `test_pool_receipts_advance_evidence_generation_and_reject_stale_snapshot`, `test_export_detects_a_materials_structure_generation_change`

- `tests/integration/test_u3_schema_upgrade_postgres.py`

  - `test_v1_upgrades_to_current_preserving_reference_evidence`, `test_v1_reference_conflict_is_refused_not_deduplicated`, `test_v1_pool_link_with_missing_category_is_refused`, `test_real_v2_upgrades_to_current_with_both_foreign_keys`, `test_tampered_or_unknown_versions_are_refused`, `test_v1_upgrade_keeps_source_kind_and_supports_real_read_write`, `test_recorded_v3_with_missing_structure_is_refused`, `test_recorded_v3_without_category_foreign_key_is_refused`, `test_wrong_primary_key_or_column_mapping_is_refused`, `test_not_valid_foreign_key_is_refused`, `test_v3_upgrades_to_v4_without_touching_business_or_evidence_rows`, `test_v4_fresh_target_has_the_read_side_contract`, `test_recorded_v4_with_a_missing_read_side_object_is_refused`, `test_v4_primary_key_tampering_is_refused`, `test_v4_check_constraint_tampering_is_refused`, `test_v4_not_null_and_type_tampering_is_refused`, `test_v4_index_tampering_is_refused`

### U3-A material owner（4 passed）

- `tests/integration/test_u3_material_owner_postgres.py`

  - `test_postgres_material_owner_crud_and_queries`, `test_task_input_admission_rejects_changed_and_deleting_material`, `test_pg_lifecycle_fence_serializes_concurrent_writes`, `test_pg_cleaning_freezes_and_consumes_the_same_filtered_members`

### U1+U2+U3 combined migration（1 passed）

- `tests/integration/test_legacy_migration_center_postgres.py`

  - `test_combined_u1_u3_migration_runs_on_postgres`

### U3-B annotation owner（2 passed）

- `tests/integration/test_u3_annotation_owner_postgres.py`

  - `test_postgres_annotation_owner_cas_digest_labels_and_remove`, `test_concurrent_first_gt_writes_cannot_both_win`

### U3-B/C business owners（14 passed）

- `tests/integration/test_u3_negative_pool_postgres.py`

  - `test_postgres_negative_pool_categories_members_and_candidates`, `test_concurrent_member_operations_cannot_share_one_revision`, `test_deleted_material_cannot_join_the_pool`, `test_postgres_restricted_identity_members_aliases_and_project_isolation`, `test_postgres_consume_many_and_fingerprint_match_the_row_oracle`

- `tests/integration/test_u3_picker_filters_postgres.py`

  - `test_picker_provider_filters_dataset_split_quality_and_batch`

- `tests/integration/test_u3_picker_pg_page.py`

  - `test_picker_page_reads_formal_gt_and_payload_filters`, `test_selection_context_reads_admitted_provider_revisions`, `test_selected_project_images_merges_pg_gt`, `test_zip_sources_page_reads_postgres_batches`, `test_role_page_cache_invalidates_on_annotation_change`, `test_role_cache_key_binds_authority_and_never_publishes_stale`

- `tests/integration/test_u3_picker_api_postgres.py`

  - `test_picker_http_contracts_on_an_admitted_project`

- `tests/integration/test_u3_joint_switch_postgres.py`

  - `test_joint_migration_admission_business_and_rollback`

### U3 P1 picker read（41 passed）

- `tests/integration/test_u3_picker_read_postgres.py`

  - `test_base_filters_match_the_sqlite_baseline`, `test_label_and_formal_gt_filters_match_the_baseline`, `test_negative_pool_filters_match_the_baseline`, `test_page_and_cursor_pagination_match_the_baseline`, `test_invalid_or_stale_cursors_are_refused`, `test_batch_reads_are_bounded_and_scoped`, `test_legacy_references_are_reported_as_unproven`, `test_project_identity_binding_prevents_cross_project_reads`, `test_snapshot_context_is_repeatable_read_only`, `test_stale_and_non_ready_snapshots_are_refused`, `test_owner_structure_change_is_stale_and_unverifiable_without_source`, `test_projection_and_query_failures_are_not_empty_results`, `test_count_page_and_annotations_share_one_mvcc_snapshot`, `test_negative_confirmation_projection_authority`, `test_candidate_iteration_is_bounded_and_complete`, `test_sqlite_provider_delegates_to_the_existing_picker_engine`, `test_owner_equivalence_fails_closed`, `test_verify_owner_false_reads_the_imported_snapshot_only`, `test_candidate_stream_default_batch_and_cursor_resume`, `test_payload_and_receipt_dto_contract`, `test_receipt_absent_and_present_empty_states`, `test_pool_lifecycle_payload_variants_match_sqlite`, `test_filter_normalisation_and_date_errors_match`, `test_read_session_reuses_one_mvcc_snapshot`, `test_read_session_candidates_consume_cursor_and_refuse_page`, `test_confirmation_structure_must_agree_with_evidence_and_table_state`

### U3 P2 business read（36 passed）

- `tests/integration/test_u3_picker_business_postgres.py`

  - `test_history_policies_match_the_owner_and_sqlite_pickers`, `test_sample_roles_reuse_the_existing_classifier`, `test_confirmation_receipt_validation_is_strict`, `test_composite_filters_page_after_every_business_predicate`, `test_cursor_is_bound_to_history_and_snapshot`, `test_incomplete_or_unavailable_history_never_becomes_unused`, `test_same_postgres_provider_serves_concurrent_business_reads`, `test_candidate_sets_and_selection_digest_are_equivalent`, `test_deferred_early_exit_still_verifies_history`, `test_exact_count_falls_back_when_page_item_has_no_created_at`, `test_real_task_status_change_rejects_cursor_without_usage_revision_change`, `test_swapped_active_task_statuses_are_detected_even_with_equal_counts`, `test_central_task_owner_path_and_cross_project_guard`, `test_formal_selection_keeps_history_and_test_protection`, `test_real_confirmation_receipt_chain`, `test_pg_session_keeps_candidates_gt_and_receipts_in_one_snapshot`, `test_frozen_selection_reference_matches_the_business_set`, `test_bounded_batches_do_not_accumulate_or_recheck_everything`, `test_candidate_stream_consumes_a_business_cursor`, `test_roles_match_the_original_role_page`, `test_browse_mode_keeps_the_real_confirmation_role`, `test_selection_reference_api_matches_sqlite_and_postgres`, `test_selection_reference_api_matches_confirmed_negative_role`, `test_pending_review_is_browsable_and_reference_freeze_does_not_grant_admission`, `test_selection_reference_api_matches_target_algorithm_pool`, `test_reserved_test_is_browsable_but_not_train_freezable`, `test_selection_reference_api_matches_history_qualification`, `test_selection_reference_api_matches_retired_material`, `test_business_and_picker_algorithm_targets_must_agree`, `test_confirmed_negative_must_also_belong_to_target_algorithm_pool`, `test_formal_selection_reference_matches_sqlite_and_postgres`, `test_session_holds_one_fixed_task_snapshot_across_batches`, `test_status_change_and_restore_between_batches_is_not_mixed`, `test_overlapping_sessions_are_rejected_and_released`, `test_status_change_without_restore_between_batches_fails_closed`, `test_borrow_is_atomic_across_threads_and_releases`

### U3 P3-B2/B3/B4 incremental（15 passed）

- `tests/integration/test_u3_incremental_sync_postgres.py`

  - `test_material_batch_advances_cursor_and_invalidates_ready`, `test_digest_conflict_and_sequence_gap_do_not_advance_the_cursor`, `test_annotation_and_confirmation_events_apply_in_order`, `test_negative_pool_and_project_isolation`, `test_failure_before_cursor_advance_rolls_back_the_projection`, `test_b3_publish_ready_after_all_streams_align`, `test_b3_export_high_water_then_new_event_is_not_lost`, `test_b4_gap_blocks_sync_and_controlled_rebuild_recovers`, `test_b4_incremental_evidence_identity_matches_full_snapshot`, `test_b4_cursor_and_applied_evidence_do_not_regress`, `test_b3_legacy_project_without_log_gets_zero_baseline`, `test_controlled_sync_runner_is_disabled_by_default_and_bounded`, `test_change_log_governance_is_read_only_and_conservative`, `test_sync_runner_scopes_projects_and_rejects_bad_identity`, `test_b3_publish_failure_keeps_previous_identity_and_stale`

### U3 2k smoke / freeze / history（各1 passed）

- `tests/integration/test_u3_scale_postgres.py`

  - `test_postgres_picker_and_training_input_scale`

- `tests/integration/test_u3_pg_history_isolation.py`

  - `test_history_isolation_reads_postgres_material_identity`

- `tests/api/test_training_request.py`
  - `test_full_input_freeze_12_pg_handler_run`

- `tests/api/test_training_request.py`
  - `test_full_input_freeze_scale_real_handler_run` (2k smoke 阶段调用；大规模矩阵未执行)

## 6. 2026-12-21 后续第5批 · 只加切换预检证据

- 实现基线仍是 SQLite 正式 Owner；本轮只新增 `tests/api/test_v53_provider_compatibility_diagnostic.py`（6 passed）并复跑 U1/U2/U3 provider 边界测试，四文件共55 passed。没有改生产/数据库行为，没有启动本地 PostgreSQL、hosted 或压力测试。
- **U1/U2/U3 对账证据索引**：仍以本文 §1–3 的既有 hosted run/artifact 与 JUnit 为准（U1 `postgres-contracts.xml`/`provider-boundary.xml`；U2 `storage-source-postgres.xml` 及 job JUnit；U3 p0/material owner/annotation/business/p1/p2/p3 各自 XML）。这些是旧SHA的真实PG证据，不是本轮最终SHA结果；本轮未重跑高成本PG作业，不把绿灯覆盖未列域。U1算法读写/指针/版本和U2导入导出的跨端断言、U3 P1/P2多组与SQLite/oracle对比为双端或oracle；U1 schema/migration/部分retirement、U3材料/标注owner多数是PG-only；20k/30k/200k矩阵仍是旧run跳过/未执行。
- **新增拒绝合同**：selected `MATERIAL_STORE_PROVIDER=postgresql` 且缺DSN/无admission/Provider不可用时，U3 material及annotation工厂真实抛 `MaterialStoreProviderError`/连接不可用异常，永不返回已有SQLite；U1/U2既有工厂边界同样fail-closed，SQLite默认仍打开。此本地证据是provider边界/模拟不可用连接，不等同于真实PG16服务成功或不可达复测。D2 §4的未单列 U2/U3跨端 unavailable **仍未升级为真实PG验收**。
- **v53兼容链诊断（已证实产品缺陷，未按授权修复）**：`_v53_core_revisions` 的 algorithm 经 `algorithms._algorithm_repository → open_algorithm_repository` 是 provider-aware（selected PG无DSN抛 `ALGORITHM_POSTGRES_DSN_MISSING`）；material 经 `app.material_store → open_material_repository` 是provider-aware且unavailable拒绝。annotation 却直接 `AnnotationRepository(project_dir(...))`，绕过 `open_annotation_repository` 的admission/DSN/provider工厂；隔离diagnostic在selected-PG material provider注入后仍返回SQLite annotation revision/summary，而公开annotation工厂同环境会拒。`_v53_build_core_snapshot` 同样用 provider-aware algorithm presentation + material store，但annotation直接SQLite。此混源可能让v53兼容快照读取旧SQLite标注；`authority_cutover.preflight` 的结论仍由独立条件计算，不因该缺陷改判。仅登记缺陷，未改v53 owner/权限/恢复/默认。
- **下一步判定**：小夹具/本轮Batch3观测没有锁等待或事务排队的重复证据，不能用PG当性能修复；大负载对照、真实PG unavailable复测、hosted最终SHA、正式切换和恢复演习分别需独立预算/授权。结论保持 **`CUTOVER_NOT_READY`**。

## 7. annotation summary 实现与 v53 标注读取接入（2026-12-21）

- **基线与白名单**：开工 `ad8de427034834f8a16f254c5a9d55485ed9c0f7`。本批只改 `platform_core/annotation_postgres_repository.py`、`tests/integration/test_u3_annotation_owner_postgres.py` 与本文件；未改 app.py/v53、Provider/Picker、库表/索引、写入删除逻辑、SQLite summary、Material summary 或生产数据。
- **后续 v53 标注读取接入（基线 `cbf3545aa2cac751da35c5c9502b465ec539c465`，实现提交 `155e6170d507ae5fe291184abfe97c371fa65fba`）**：新增内部 helper `_v53_annotation_repository(project_id)`，只调用既有 `open_annotation_repository(project_dir(project_id))`。`_v53_core_revisions` 的 `annotation` revision、`_v53_build_core_snapshot` 的 `annotation_summary` 与 `_v53_build_snapshot(core_only=False)` 的 `annotation_summary` 都改由该工厂返回的仓储读取；默认未选 PG 时仍由同一工厂返回 SQLite Owner。未改 `app.py` 其他模块、Provider选择逻辑、默认数据库、Picker、权限、Schema、写删逻辑、后台 worker、恢复流程或 API路径/状态。缺 DSN/admission 由工厂拒绝；`PostgresAnnotationRepository._connect` 失败在 revision/summary读取路径直接抛出，不回落 SQLite，不返回旧摘要。
- **缓存校验修正（基线 `878a077601a5cf56c6b7c6217bda63862c274240`）**：核心/完整快照都写内部 `_v53_annotation_authority` 与 `_v53_annotation_revision`（后者来自当前标注仓储），公开 `respond()` 移除这两个字段。`_v53_annotation_snapshot_authority_current` 对缺失、空值或与当前 Provider 不符一律返回 False；`_v53_annotation_snapshot_is_current` 还要求缓存的 int annotation revision 等于当前 `_v53_annotation_repository(project_id).current_revision()`。`core=true` fresh 同时用 `_v53_core_revisions` 与 authority；任何 miss 仅调用既有 `_v53_start_bootstrap` 后台构建并返回既有 `BOOTSTRAP_PENDING` 503，请求内不重建、不返回旧摘要。`core=false` 完整快照在标记/修订缺失或变化时经 `_v53_build_snapshot` 从当前 Provider 重建摘要、保留 projects 并更新共享缓存后返回。缓存校验/重建的数据库读取只捕获 `OSError`、`sqlite3.Error` 及可选 `psycopg.OperationalError/InterfaceError`，返回既有 `BOOTSTRAP_DATABASE_UNAVAILABLE`（SQLite busy/locked 为 `BOOTSTRAP_DATABASE_BUSY`）503、`Cache-Control:no-store`，不含 `annotation_summary`；不 catch 所有异常、不回落 SQLite、不返回零。断线解除后的下一请求重新校验并回读当前摘要。
- **v53定向回归（先写测试）**：`tests/api/test_v53_annotation_provider_integration.py` 现有 10 条：静态默认 SQLite 三入口、隔离选择 PG 的实际 revision/summary、缺 DSN/连接拒绝、core/full 同 revision 跨 Provider 缓存 miss、4 条缓存审计回归（缺失标记 core=true 后台 miss 且不内联重建；缺失标记 core=false 当前 Provider 重建；同仓储类的 PG 完整快照先验证 revision，摘要变化刷新并再次命中；缓存探测断线回既有带 retry 语义的数据库不可用 503、无旧摘要，恢复后回读新摘要）。`test_v53_provider_compatibility_diagnostic.py` 仍为 provider-aware 回归。修改了 `test_material_response_performance.py`、`test_training_job_visibility.py`、`test_training_read_only_legacy_maintenance.py`、`tests/performance/test_platform_hot_paths.py` 中手写缓存夹具以带真实当前 SQLite authority/revision（不再以缺标记当作命中，无业务断言放宽）。本地 `python -m pytest -q -rs tests/api/test_v53_annotation_provider_integration.py tests/api/test_v53_provider_compatibility_diagnostic.py tests/api/test_bootstrap_core_lifecycle.py` **26 passed**；四个手写缓存夹具回归 **4 passed**；`test_model_configs.py` 单独复跑 **27 passed**（合并运行曾见一条无关 mother-scan FAILED、单测通过，未改该模块）。未运行全仓。既有 `.github/workflows/v42.25-release-regression.yml` 已包含新回归文件，不新增 workflow。
- **完整快照边界修正（基线 `364601b0ff4eafb0de4b91c4884117be97f95716`）**：`_v53_build_snapshot(core_only=False)` 用同一 `annotation_repository` 在 `summary()` 前后各读一次 `current_revision()`，不一致即抛既有 `ValueError("BOOTSTRAP_REVISION_CHANGED")`。`_v53_read_snapshot_or_error` 统一处理 core=false 的冷启动、显式刷新、热缓存验证/重建以及项目计数读取：仅捕获既有 `_v53_database_read_error_types` 返回 `BOOTSTRAP_DATABASE_UNAVAILABLE`（SQLite busy/locked 原码 `BOOTSTRAP_DATABASE_BUSY`），只对明确的 `BOOTSTRAP_REVISION_CHANGED` 返回既有 `BOOTSTRAP_PENDING` 503（`Retry-After:1`、`Cache-Control:no-store`、无 `annotation_summary`）；其他 ValueError/RuntimeError 不吞。`psycopg.OperationalError/InterfaceError` 仅当驱动已加载时从 `sys.modules` 识别，不在 `app.py` 直接 import，满足既有 provider-boundary 静态合同。revision 变化时本次完整快照不赋值给 `_V53_BOOTSTRAP_SNAPSHOT`，失败前共享缓存保持旧值；连接恢复/稳定 revision 的下一请求重新构建、返回并缓存新摘要。core=true 的后台流程未改。默认 SQLite、Provider、Picker、Schema、生产配置未改。
- **审计边界回归**：`test_v53_annotation_provider_integration.py` 增补：前三场景在 `364601b0` 先红后绿；冷启动断线→503 DB_UNAVAILABLE/no-store/无摘要/空缓存→恢复200并缓存；显式刷新断线→503/no-store/无摘要/缓存对象未覆盖→恢复200新摘要；构建中摘要读出后 revision 变化→503 BOOTSTRAP_PENDING/Retry-After1/no-store/无摘要/共享缓存不覆盖→稳定后200并缓存，再命中不读摘要；SQLite busy/locked 保护回归在实现后通过，冷启动/显式刷新仍返回BOOTSTRAP_DATABASE_BUSY。现有文件由10条增至15条；三文件定向 **31 passed**（含既有26项），四个手写SQLite缓存夹具定向 **4 passed**。未跑全仓；本地隔离PG仍是真实仓储类+admission/env+替换`_connect`，非现场真实PG。新最终SHA hosted待查，`CI_PENDING`。
- **实现 `SUMMARY_IMPLEMENTATION=IMPLEMENTED`（真实 PG 尚未本地执行）**：`PostgresAnnotationRepository.summary(self) -> dict[str, int]` 放在现有读取方法区，沿用 `closing(self._connect())` 与 cursor。单次参数化聚合：`SELECT annotation_state, COUNT(*) AS total FROM {SCHEMA}.annotation WHERE project_id = %s GROUP BY annotation_state`，参数只绑定 `self.project_id`。返回值用现有 `STATES` 初始化 `unannotated/annotated/confirmed_empty` 三合法桶为0，再以数据库分组结果覆盖同名状态，计数 `int`，`total=sum(counts.values())`；空库四键均0。与 SQLite `AnnotationRepository.summary()` 一致：只统计正式 annotations 持久行、同图多框一条、只有素材行不进任何桶、confirmed_empty只来自真实持久state；保留数据库实际返回的额外状态键，不合并/丢弃。未加 boxes/revision/缓存/分页/前端统计/回退；不初始化 Schema、不写数据、不改 revision；连接失败不catch、不返回零、不读SQLite。SQLite `annotations`表CHECK只允许三合法态；PG `w3_material_gt.annotation.annotation_state`当前DDL无CHECK，故实现保留异常实际键但不造脏数据、不改Schema。
- **验收测试（真实PG夹具）**：`tests/integration/test_u3_annotation_owner_postgres.py::test_annotation_summary_sqlite_postgres_parity` 使用两个独立项目ID `u3-annotation-summary-a/b`，真实隔离 PG 初始化+SQLite 临时项目目录；每一阶段两端实际 summary 必须相等且等于显式预期，键集合精确为四键且 `type(v) is int`。场景：①空项目0；两项目建只有素材的图片并普通读取后仍0；② A 持久化 `unannotated/annotated/confirmed_empty` 各1，annotated 的2框仍只算1条，预期三桶1+total3；③ B 对同名 image_id 分别以 confirmed_empty/annotated 写不同状态，A 仍 {1,1,1,total3}，B {0,1,1,total2}，项目隔离；④ 业务 `remove` 删除 A 的 annotated 行后 A {unannotated1,annotated0,confirmed_empty1,total2}（未把删除计为unannotated），B不变；⑤ 固定状态下记录前后两端 `current_revision()`，重复 summary 结果稳定、revision 不变。清理仅覆盖本用例两项目。实现前已用 `hasattr(PostgresAnnotationRepository,'summary') == False` 确认缺失能力；不把mock、SQL字符串或静态检查当双端对账。
- **验证/证据状态**：本地命令 `python -m pytest -q -rs --confcutdir=tests/integration tests/integration/test_u3_annotation_owner_postgres.py -k annotation_summary_sqlite_postgres_parity` 因环境无 `MC_TEST_POSTGRES_DSN` 在模块级 **SKIPPED**，故本地真实 PG 的修前失败/修后通过均 **NOT_RUN**；仅做Python编译、补充的离线方法返回值/参数绑定烟雾，不充当 parity。真实对账证据只认现有 `.github/workflows/storage-cache-governance.yml` 的 **U3-B PostgreSQL annotation owner contracts** 步骤：它运行本目标文件并生成 `u3-b-annotation-owner-postgres.xml`。推送后按最终准确SHA查一次快照；只有该 job 执行了新增用例且 JUnit 明确该具体用例通过、无skip，才能记 `SUMMARY_PARITY=CI_PASS`；当前 **`SUMMARY_PARITY=CI_PENDING`**，没有触发新 workflow/规模作业。
- **状态分列**：`V53_INTEGRATION=LOCALLY_VERIFIED / CI_PENDING`（上述工厂接线及缓存回归仅本地隔离验证，生产/现场真实 PG 与 hosted 最终SHA待独立证据）；`PG_CUTOVER=CUTOVER_NOT_READY`，未启用正式 PG Picker/写入权威、未改默认、未做切回或恢复演习，未宣布切换。`MaterialRepository.summary()` 是另一合同，本批不改、不代做四字段对账；`SUMMARY_IMPLEMENTATION` 仍为已实现的既有方法，`SUMMARY_PARITY` 由新 SHA 的 U3-B 真PG JUnit 另验。
