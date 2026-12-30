"""Squashed migration of the ``django_tasks_database`` app."""

# The installed package's migrations that ``0001_initial`` here stands in for.
FOLDED: tuple[str, ...] = (
    "0001_initial",
    "0002_alter_dbtaskresult_options",
    "0003_dbtaskresult_enqueued_at_dbtaskresult_finished_at",
    "0004_dbtaskresult_started_at",
    "0005_alter_dbtaskresult_priority_and_more",
    "0006_alter_dbtaskresult_args_kwargs_and_more",
    "0007_add_separate_results_fields",
    "0008_separate_results_field",
    "0009_remove_results_field",
    "0010_alter_dbtaskresult_status",
    "0011_rename_complete_status",
    "0012_add_separate_exception_fields",
    "0013_separate_exception_fields",
    "0014_remove_dbtaskresult_exception_data",
    "0015_correctly_order_run_after",
    "0016_remove_dbtaskresult_django_task_new_ordering_idx_and_more",
    "0017_dbtaskresult_metadata",
    "0018_rename_succeeded_status",
    "0019_rename_django_task_new_ordering_idx_tasks_db_new_ordering_idx_and_more",
    "0020_update_db_task_result_ordering",
    "0021_conditional_partial_index_ordering",
)
