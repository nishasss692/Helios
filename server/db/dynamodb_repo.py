"""DynamoDB implementation of HeliosRepository (one table per entity, 5 RCU / 5 WCU). OWNER: Person B."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from .repository import (
    ApprovalRecord,
    AuditImmutableError,
    ConfigVersionRecord,
    EnsembleMetadataRecord,
    PlanRecord,
    PlanStatusEventRecord,
    ReplaySessionRecord,
    RunEventRecord,
    RunRecord,
    ToolCallRecord,
)

PROVISIONED_THROUGHPUT = {"ReadCapacityUnits": 1, "WriteCapacityUnits": 1}


def _to_ddb(val: Any) -> Any:
    if isinstance(val, float):
        return Decimal(str(val))
    if isinstance(val, dict):
        return {k: _to_ddb(v) for k, v in val.items() if v is not None}
    if isinstance(val, list):
        return [_to_ddb(v) for v in val]
    return val


def _from_ddb(val: Any) -> Any:
    if isinstance(val, Decimal):
        return int(val) if val == int(val) else float(val)
    if isinstance(val, dict):
        return {k: _from_ddb(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_from_ddb(v) for v in val]
    return val


class DynamoDBRepository:
    """DynamoDB repository: 8 tables (one per entity), 5 RCU / 5 WCU, write-once audit tables."""

    def __init__(
        self,
        table_prefix: str = "helios_",
        region_name: str = "us-east-1",
        endpoint_url: str | None = None,
    ) -> None:
        self._prefix = table_prefix
        self._ddb = boto3.resource("dynamodb", region_name=region_name, endpoint_url=endpoint_url)
        self._client = self._ddb.meta.client

    def _t(self, entity: str):
        return self._ddb.Table(f"{self._prefix}{entity}")

    def ensure_tables(self) -> None:
        """Create all 8 tables with 5 RCU / 5 WCU if missing (used in tests / DynamoDB Local)."""
        existing = set(self._client.list_tables().get("TableNames", []))
        specs: list[dict[str, Any]] = [
            {
                "TableName": f"{self._prefix}tool_call",
                "KeySchema": [{"AttributeName": "tool_call_id", "KeyType": "HASH"}],
                "AttributeDefinitions": [
                    {"AttributeName": "tool_call_id", "AttributeType": "S"},
                    {"AttributeName": "plan_id", "AttributeType": "S"},
                    {"AttributeName": "created_at", "AttributeType": "S"},
                ],
                "GlobalSecondaryIndexes": [
                    {
                        "IndexName": "by_plan_id",
                        "KeySchema": [
                            {"AttributeName": "plan_id", "KeyType": "HASH"},
                            {"AttributeName": "created_at", "KeyType": "RANGE"},
                        ],
                        "Projection": {"ProjectionType": "ALL"},
                        "ProvisionedThroughput": PROVISIONED_THROUGHPUT,
                    }
                ],
                "ProvisionedThroughput": PROVISIONED_THROUGHPUT,
            },
            {
                "TableName": f"{self._prefix}plan",
                "KeySchema": [{"AttributeName": "plan_id", "KeyType": "HASH"}],
                "AttributeDefinitions": [{"AttributeName": "plan_id", "AttributeType": "S"}],
                "ProvisionedThroughput": PROVISIONED_THROUGHPUT,
            },
            {
                "TableName": f"{self._prefix}plan_status_event",
                "KeySchema": [
                    {"AttributeName": "plan_id", "KeyType": "HASH"},
                    {"AttributeName": "event_ts_id", "KeyType": "RANGE"},
                ],
                "AttributeDefinitions": [
                    {"AttributeName": "plan_id", "AttributeType": "S"},
                    {"AttributeName": "event_ts_id", "AttributeType": "S"},
                ],
                "ProvisionedThroughput": PROVISIONED_THROUGHPUT,
            },
            {
                "TableName": f"{self._prefix}approval",
                "KeySchema": [
                    {"AttributeName": "plan_id", "KeyType": "HASH"},
                    {"AttributeName": "approval_id", "KeyType": "RANGE"},
                ],
                "AttributeDefinitions": [
                    {"AttributeName": "plan_id", "AttributeType": "S"},
                    {"AttributeName": "approval_id", "AttributeType": "S"},
                ],
                "ProvisionedThroughput": PROVISIONED_THROUGHPUT,
            },
            {
                "TableName": f"{self._prefix}replay_session",
                "KeySchema": [{"AttributeName": "session_id", "KeyType": "HASH"}],
                "AttributeDefinitions": [{"AttributeName": "session_id", "AttributeType": "S"}],
                "ProvisionedThroughput": PROVISIONED_THROUGHPUT,
            },
            {
                "TableName": f"{self._prefix}config_version",
                "KeySchema": [
                    {"AttributeName": "config_name", "KeyType": "HASH"},
                    {"AttributeName": "version", "KeyType": "RANGE"},
                ],
                "AttributeDefinitions": [
                    {"AttributeName": "config_name", "AttributeType": "S"},
                    {"AttributeName": "version", "AttributeType": "S"},
                ],
                "ProvisionedThroughput": PROVISIONED_THROUGHPUT,
            },
            {
                "TableName": f"{self._prefix}run",
                "KeySchema": [{"AttributeName": "run_id", "KeyType": "HASH"}],
                "AttributeDefinitions": [{"AttributeName": "run_id", "AttributeType": "S"}],
                "ProvisionedThroughput": PROVISIONED_THROUGHPUT,
            },
            {
                "TableName": f"{self._prefix}run_event",
                "KeySchema": [
                    {"AttributeName": "run_id", "KeyType": "HASH"},
                    {"AttributeName": "seq", "KeyType": "RANGE"},
                ],
                "AttributeDefinitions": [
                    {"AttributeName": "run_id", "AttributeType": "S"},
                    {"AttributeName": "seq", "AttributeType": "N"},
                ],
                "ProvisionedThroughput": PROVISIONED_THROUGHPUT,
            },
            {
                "TableName": f"{self._prefix}ensemble_metadata",
                "KeySchema": [{"AttributeName": "ensemble_id", "KeyType": "HASH"}],
                "AttributeDefinitions": [{"AttributeName": "ensemble_id", "AttributeType": "S"}],
                "ProvisionedThroughput": PROVISIONED_THROUGHPUT,
            },
        ]
        for spec in specs:
            if spec["TableName"] not in existing:
                self._client.create_table(**spec)

    # Audit: tool_call (write-once)
    def put_tool_call(self, record: ToolCallRecord) -> None:
        item = _to_ddb(record.model_dump())
        try:
            self._t("tool_call").put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(tool_call_id)",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise AuditImmutableError(f"tool_call {record.tool_call_id} already exists.") from exc
            raise

    def get_tool_call(self, tool_call_id: str) -> ToolCallRecord | None:
        item = self._t("tool_call").get_item(Key={"tool_call_id": tool_call_id}).get("Item")
        return ToolCallRecord(**_from_ddb(item)) if item else None

    def list_tool_calls(self, plan_id: str | None = None) -> list[ToolCallRecord]:
        if plan_id is not None:
            resp = self._t("tool_call").query(
                IndexName="by_plan_id",
                KeyConditionExpression=Key("plan_id").eq(plan_id),
                ScanIndexForward=True,
            )
            items = resp.get("Items", [])
        else:
            resp = self._t("tool_call").scan()
            items = sorted(resp.get("Items", []), key=lambda x: str(x.get("created_at", "")))
        return [ToolCallRecord(**_from_ddb(i)) for i in items]

    # plan
    def put_plan(self, record: PlanRecord) -> None:
        self._t("plan").put_item(Item=_to_ddb(record.model_dump()))

    def get_plan(self, plan_id: str) -> PlanRecord | None:
        item = self._t("plan").get_item(Key={"plan_id": plan_id}).get("Item")
        return PlanRecord(**_from_ddb(item)) if item else None

    def update_plan_status(self, plan_id: str, status: str, updated_at: str) -> None:
        self._t("plan").update_item(
            Key={"plan_id": plan_id},
            UpdateExpression="SET #s = :s, updated_at = :u",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":s": status, ":u": updated_at},
        )

    # Audit: plan_status_event (write-once)
    def put_plan_status_event(self, record: PlanStatusEventRecord) -> None:
        item = _to_ddb(record.model_dump())
        item["event_ts_id"] = f"{record.created_at}#{record.event_id}"
        try:
            self._t("plan_status_event").put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(plan_id) AND attribute_not_exists(event_ts_id)",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise AuditImmutableError(f"plan_status_event {record.event_id} already exists.") from exc
            raise

    def list_plan_status_events(self, plan_id: str) -> list[PlanStatusEventRecord]:
        resp = self._t("plan_status_event").query(
            KeyConditionExpression=Key("plan_id").eq(plan_id),
            ScanIndexForward=True,
        )
        items = []
        for raw in resp.get("Items", []):
            d = _from_ddb(raw)
            d.pop("event_ts_id", None)
            items.append(PlanStatusEventRecord(**d))
        return items

    # Audit: approval (write-once)
    def put_approval(self, record: ApprovalRecord) -> None:
        item = _to_ddb(record.model_dump())
        try:
            self._t("approval").put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(plan_id) AND attribute_not_exists(approval_id)",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise AuditImmutableError(f"approval {record.approval_id} already exists.") from exc
            raise

    def list_approvals(self, plan_id: str) -> list[ApprovalRecord]:
        resp = self._t("approval").query(KeyConditionExpression=Key("plan_id").eq(plan_id))
        items = sorted(resp.get("Items", []), key=lambda x: str(x.get("created_at", "")))
        return [ApprovalRecord(**_from_ddb(i)) for i in items]

    # replay_session
    def put_replay_session(self, record: ReplaySessionRecord) -> None:
        self._t("replay_session").put_item(Item=_to_ddb(record.model_dump()))

    def get_replay_session(self, session_id: str) -> ReplaySessionRecord | None:
        item = self._t("replay_session").get_item(Key={"session_id": session_id}).get("Item")
        return ReplaySessionRecord(**_from_ddb(item)) if item else None

    # config_version
    def put_config_version(self, record: ConfigVersionRecord) -> None:
        self._t("config_version").put_item(Item=_to_ddb(record.model_dump()))

    def get_config_version(self, config_name: str, version: str | None = None) -> ConfigVersionRecord | None:
        if version is not None:
            item = (
                self._t("config_version")
                .get_item(Key={"config_name": config_name, "version": version})
                .get("Item")
            )
            return ConfigVersionRecord(**_from_ddb(item)) if item else None
        resp = self._t("config_version").query(KeyConditionExpression=Key("config_name").eq(config_name))
        items = sorted(resp.get("Items", []), key=lambda x: str(x.get("created_at", "")), reverse=True)
        return ConfigVersionRecord(**_from_ddb(items[0])) if items else None

    # run
    def put_run(self, record: RunRecord) -> None:
        self._t("run").put_item(Item=_to_ddb(record.model_dump()))

    def get_run(self, run_id: str) -> RunRecord | None:
        item = self._t("run").get_item(Key={"run_id": run_id}).get("Item")
        return RunRecord(**_from_ddb(item)) if item else None

    def update_run(
        self,
        run_id: str,
        status: str,
        progress: float,
        updated_at: str,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None:
        expr = "SET #s = :s, progress = :p, updated_at = :u"
        vals: dict[str, Any] = {":s": status, ":p": Decimal(str(progress)), ":u": updated_at}
        if result is not None:
            expr += ", #r = :r"
            vals[":r"] = _to_ddb(result)
        if error is not None:
            expr += ", #e = :e"
            vals[":e"] = error
        names = {"#s": "status"}
        if result is not None:
            names["#r"] = "result"
        if error is not None:
            names["#e"] = "error"
        self._t("run").update_item(
            Key={"run_id": run_id},
            UpdateExpression=expr,
            ExpressionAttributeNames=names,
            ExpressionAttributeValues=vals,
        )

    # Audit: run_event (write-once)
    def put_run_event(self, record: RunEventRecord) -> None:
        item = _to_ddb(record.model_dump())
        try:
            self._t("run_event").put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(run_id) AND attribute_not_exists(seq)",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise AuditImmutableError(f"run_event ({record.run_id}, {record.seq}) already exists.") from exc
            raise

    def list_run_events(self, run_id: str, after_seq: int = 0) -> list[RunEventRecord]:
        resp = self._t("run_event").query(
            KeyConditionExpression=Key("run_id").eq(run_id) & Key("seq").gt(after_seq),
            ScanIndexForward=True,
        )
        return [RunEventRecord(**_from_ddb(i)) for i in resp.get("Items", [])]

    # ensemble_metadata
    def put_ensemble_metadata(self, record: EnsembleMetadataRecord) -> None:
        self._t("ensemble_metadata").put_item(Item=_to_ddb(record.model_dump()))

    def get_ensemble_metadata(self, ensemble_id: str) -> EnsembleMetadataRecord | None:
        item = self._t("ensemble_metadata").get_item(Key={"ensemble_id": ensemble_id}).get("Item")
        return EnsembleMetadataRecord(**_from_ddb(item)) if item else None
