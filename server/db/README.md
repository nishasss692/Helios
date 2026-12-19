# server/db (Person B)

Backend-agnostic `HeliosRepository` interface (`server/db/repository.py`) with two implementations selected by `HELIOS_DB_BACKEND` (`sqlite` default, or `dynamodb`).

## DynamoDB Schema (1 table per entity, 1 RCU / 1 WCU)

| Entity | Table Name (`<prefix>entity`) | Partition Key (PK) | Sort Key (SK) | GSIs | Write-Once Audit? |
|---|---|---|---|---|---|
| `tool_call` | `helios_tool_call` | `tool_call_id` (S) | — | `by_plan_id` (PK `plan_id` S, SK `created_at` S, 1 RCU / 1 WCU) | Yes (`attribute_not_exists(tool_call_id)`) |
| `plan` | `helios_plan` | `plan_id` (S) | — | None | No |
| `plan_status_event` | `helios_plan_status_event` | `plan_id` (S) | `event_ts_id` (S) | None | Yes (`attribute_not_exists(plan_id) AND attribute_not_exists(event_ts_id)`) |
| `approval` | `helios_approval` | `plan_id` (S) | `approval_id` (S) | None | Yes (`attribute_not_exists(plan_id) AND attribute_not_exists(approval_id)`) |
| `replay_session` | `helios_replay_session` | `session_id` (S) | — | None | No |
| `config_version` | `helios_config_version` | `config_name` (S) | `version` (S) | None | No |
| `run` | `helios_run` | `run_id` (S) | — | None | No |
| `ensemble_metadata` | `helios_ensemble_metadata` | `ensemble_id` (S) | — | None | No |

Audit tables (`tool_call`, `plan_status_event`, `approval`) are append-only: writes use `ConditionExpression` `attribute_not_exists(...)` and the Lambda IAM policy explicitly denies `dynamodb:UpdateItem`, `dynamodb:DeleteItem`, and `dynamodb:DeleteTable`.

Plan status vocabulary: `proposed` | `approved` | `rejected` | `superseded`.
