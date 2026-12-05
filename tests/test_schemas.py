import pytest

from dgi import schemas
from dgi.canonical import hash_value


def test_all_schemas_are_valid_draft_2020_12():
    for name in schemas.SCHEMA_NAMES:
        schemas.load_schema(name)


def test_spec_capability_example_validates():
    """The illustrative payload of spec §8.8, completed with the fields Phase 1 requires."""
    grant = {
        "operation": "grantCapability",
        "grant_id": "cap-000001",
        "network_id": "dgi-local-mock",
        "subject": {"node_id": "node-A", "agent_id": "agent-research-01"},
        "capability": {"resource": "research_workspace", "action": "submit_hypothesis",
                       "scope": {"project_id": "project-001"}},
        "constraints": {"valid_from": 1800000000, "expires_at": 1800086400, "max_uses": 100},
        "consistency_class": "bounded",
        "issuer": "authorized-issuer-id",
        "issuer_sequence": 17,
        "nonce": "unique-random-value",
        "authorization_epoch": 4,
        "authorization_proof": "multisig-proof-reference",
        "previous_state_hash": hash_value({"genesis": True}),
    }
    schemas.validate("capability_grant", grant)
    with pytest.raises(schemas.SchemaError, match="consistency_class"):
        schemas.validate("capability_grant", {**grant, "consistency_class": "whatever-is-available"})


def test_checkpoints_produced_by_nodes_validate(fed, task_map):
    result = fed.workflow.run(task_map["math-001"])
    for cp_id in result.checkpoint_ids:
        schemas.validate("checkpoint", fed.registry.state.checkpoints[cp_id])
