"""Vote-extension sign bytes against signatures made by real CometBFT v0.40.1 nodes (ADR 0007
§10.8 item 6.9, §17.3).

The vectors were taken from the inclusion reports of committed blocks on four local validators
(``dgi.cometbft.net``), from a height that committed in round 0 and one that committed in round 1,
so the round field is encoded both ways (protobuf leaves a zero field out). Each signature must
verify over :func:`dgi.consensus.vote_extension_sign_bytes`, and only over the height, round and
chain id it was made for.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from dgi.consensus import vote_extension_sign_bytes

VECTORS = json.loads((Path(__file__).parent / "data" / "cometbft-v0.40.1-extension-vectors.json").read_text())


def _verify(v, *, height=None, round_=None, chain_id=None):
    key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(v["public_key"]))
    data = vote_extension_sign_bytes(base64.b64decode(v["extension"]), v["height"] if height is None else height,
                                     v["round"] if round_ is None else round_,
                                     v["chain_id"] if chain_id is None else chain_id)
    key.verify(base64.b64decode(v["signature"]), data)


def test_the_vectors_cover_both_encodings_of_the_round():
    assert {v["round"] for v in VECTORS["vectors"]} == {0, 1}


@pytest.mark.parametrize("vector", VECTORS["vectors"], ids=lambda v: f"h{v['height']}r{v['round']}")
def test_a_real_nodes_extension_signature_verifies_over_our_sign_bytes(vector):
    _verify(vector)
    for change in ({"height": vector["height"] + 1}, {"round_": vector["round"] + 1},
                   {"chain_id": vector["chain_id"] + "x"}):
        with pytest.raises(InvalidSignature):
            _verify(vector, **change)
