import pytest

from dgi.artifacts import ArtifactStore, IntegrityError, sign_artifact, verify_artifact
from dgi.canonical import CanonicalizationError, canonical_bytes, hash_value
from dgi.keys import KeyPair, verify


def test_canonical_json_is_order_independent_and_compact():
    assert canonical_bytes({"b": 1, "a": [True, None, "é"]}) == '{"a":[true,null,"é"],"b":1}'.encode()
    assert hash_value({"x": 1, "y": 2}) == hash_value({"y": 2, "x": 1})


def test_canonical_json_rejects_floats():
    with pytest.raises(CanonicalizationError):
        canonical_bytes({"amount": 1.5})


def test_signature_is_domain_separated():
    key = KeyPair.generate()
    body = {"hello": "world"}
    sig = key.sign("net-1", "artifact", body)
    assert verify(key.public, "net-1", "artifact", body, sig)
    assert not verify(key.public, "net-2", "artifact", body, sig)  # cross-network replay
    assert not verify(key.public, "net-1", "recordCheckpoint", body, sig)  # cross-purpose replay
    assert not verify(key.public, "net-1", "artifact", {"hello": "there"}, sig)
    assert not verify(KeyPair.generate().public, "net-1", "artifact", body, sig)


def test_key_persistence_roundtrip(tmp_path):
    key = KeyPair.generate()
    key.save(tmp_path / "k")
    assert KeyPair.load(tmp_path / "k").public == key.public
    assert (tmp_path / "k").stat().st_mode & 0o077 == 0


def _artifact(store, key):
    return sign_artifact(network_id="net", key=key, node_id="node-a", agent_id="node-a/agent", model_provenance_id="m",
                         runtime_provenance_id="r", workflow_id="wf", artifact_type="hypothesis",
                         content=b'{"answer":"42"}', created_at=1, store=store)


@pytest.mark.parametrize("on_disk", [False, True])
def test_integrity_is_checked_on_read(tmp_path, on_disk):
    store = ArtifactStore(tmp_path if on_disk else None)
    art = _artifact(store, KeyPair.generate())
    assert store.get(art.content_hash) == b'{"answer":"42"}'
    store.corrupt_for_test(art.content_hash, b'{"answer":"43"}')
    with pytest.raises(IntegrityError):
        store.get(art.content_hash)


def test_artifact_signature_binds_producer():
    store, key = ArtifactStore(), KeyPair.generate()
    art = _artifact(store, key)
    assert verify_artifact(art, key.public, "net")
    assert not verify_artifact(art, key.public, "other-net")
    forged = type(art)(body={**art.body, "artifact_type": "research_synthesis"}, signer=art.signer, signature=art.signature)
    assert not verify_artifact(forged, key.public, "net")


def test_availability_is_not_integrity():
    store = ArtifactStore()
    digest = "sha256:" + "0" * 64
    assert not store.has(digest)  # a valid-looking hash says nothing about retrievability
