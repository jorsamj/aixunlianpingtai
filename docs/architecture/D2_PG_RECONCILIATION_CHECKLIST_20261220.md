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

## 7. v53 annotation summary 待评审合同（2026-12-21，未实现）

> 仅方案清单；用户要求方案审过再动实现。当前默认仍是 SQLite，代码未改。FFC `ffcde27d` 的 Frontend 失败已由测试提交 `79dcc5ed9` 修正，尚需新SHA hosted；此处不把旧SHA绿灯外推。

- **SQLite `MaterialRepository.summary()` 口径**（`platform_core/material_repository.py:1543`）：返回 `dict[str,int]`，固定四字段 `total`、`annotated`、`boxes`、`revision`。`total=COUNT(*)` 全项目素材（不受搜索/标签/存储源筛选），`annotated=COALESCE(SUM(m.annotated),0)` 来自素材投影的已标注标志（不是 annotation 表的“annotated”状态桶数），`boxes=COALESCE(SUM(m.box_count),0)`，`revision` 取同库 store revision。内部 `processing_status_counts()` 还有 `unprocessed/processed`，但 `summary()` **不返回**它们。PostgreSQL `PostgresMaterialRepository.summary()` 已存在且返回同名四字段（`annotated<>0` 计数、`SUM(box_count)`、`current_revision()`）；现hosted U3只断言过 `summary()["total"]==2`，四字段完全 parity/边界尚无统一 oracle，属于证据缺口而非缺方法。
- **SQLite `AnnotationRepository.summary()` 口径**（`platform_core/annotation_repository.py:1383`）：返回 `dict[str,int]`，来自 SQLite `annotations` 表按 `annotation_state` 的持久行聚合；固定预置合法桶 `unannotated=0`、`annotated=0`、`confirmed_empty=0`，再用组计数覆盖，最后 `total=sum(counts.values())`。**没有** `boxes`、`revision` 或按素材 status 的桶；它读 annotations Owner，不能拿 `MaterialRepository.summary()["annotated"]` 代替。空库返回三个0+total0；若表里存在额外状态值当前 SQLite 会保留额外键且 total包含它，是否允许/归一化需评审明确。FFC hosted `Algorithm PostgreSQL Runtime` run `50671144695` 的 `postgres-contracts` job `156355230313` success，但不是 v53 或 annotation summary 通过证据。
- **v53 当前真实来源**（仅诊断，未改）：`_v53_core_revisions` 的 algorithm 由 `algorithm_store_revision→open_algorithm_repository` 走 provider factory（selected PG无DSN实际拒绝）；material 由 `app.material_store→open_material_repository` 走 provider-aware，unavailable拒绝且不读SQLite；annotation 直接 `AnnotationRepository(project_dir(...))` 绕过 `open_annotation_repository`；`_v53_build_core_snapshot` 同样直接拿它的 `summary()`。诊断证明 selected-PG环境+注入material provider时仍返回SQLite annotation revision/summary；不改 `authority_cutover.preflight` 判定，结论仍 `CUTOVER_NOT_READY`。
- **PostgreSQL 所缺能力**：`PostgresAnnotationRepository`现有 `current_revision()` 和 `training_ground_truth_summary()`，**没有 `summary()`**；若只把v53改成调用 `open_annotation_repository(...).summary()`，PG路径会直接 AttributeError，不能算“可用”。需要评审是否在既有 PG annotation owner上新增只读 `summary()`：按 `project_id`过滤 `w3_material_gt.annotation` 的 `annotation_state` group，三个合法桶零补齐并计算total，不加写入/Schema迁移；并明确未知state与空库语义。material PG summary已存在，不需新写接口，但需完整字段与修订值对账。
- **最小合同用例（待审，不全写成现有已通过）**：
  1. `test_annotation_summary_sqlite_postgres_parity`：同一小夹具（空库、各1条 `annotated/unannotated/confirmed_empty`、另一项目噪声行、删除后缺行）分别跑 SQLite/PG `summary()`，精确对比四键值与整数类型，确保project隔离、零桶补齐、total语义、未知state处理最终决定。
  2. `test_material_summary_sqlite_postgres_all_fields_parity`：同小夹具比较 `total/annotated/boxes/revision` 四字段及一次 upsert/annotation更新后的revision变化，补足现有PG只断言total的证据。
  3. `test_v53_annotation_repository_is_provider_aware_or_refuses`（selected PG有完整fixture/缺DSN/不可达各一条）：`_v53_core_revisions`/`_v53_build_core_snapshot` 必须读当前admitted Provider，PG不可用抛错且不回读SQLite；SQLite默认路径响应保持。
  4. 若第1条通过后才考虑把v53的annotation accessor改为provider-aware并从factory取得summary；当前不实施、不预改v53权限/恢复/默认。
