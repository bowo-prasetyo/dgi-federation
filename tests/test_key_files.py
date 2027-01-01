"""Files with a key (ADR 0020 §3.1 item 1, check 3 of §6): what opens them, and what never does."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import pty
import subprocess
import sys

import pytest

from dgi.cli import main
from dgi.keys import (
    PASSWORD_ENV,
    PASSWORD_FILE_ENV,
    KeyFileError,
    KeyPair,
    public_of,
    read_key,
    write_key,
)

WORD = "correct horse battery"
KEY = KeyPair.from_seed(bytes(range(32)))
RAW = bytes(range(32))
PUBLIC = KEY.private_key.public_key().public_bytes_raw()
CMT = {"address": hashlib.sha256(PUBLIC).hexdigest()[:40].upper(),  # as CometBFT writes it (test_cometbft_home.py reads one of its own)
       "pub_key": {"type": "tendermint/PubKeyEd25519", "value": base64.b64encode(PUBLIC).decode()},
       "priv_key": {"type": "tendermint/PrivKeyEd25519", "value": base64.b64encode(RAW + PUBLIC).decode()}}


@pytest.fixture(autouse=True)
def _no_password(monkeypatch):
    for name in (PASSWORD_ENV, PASSWORD_FILE_ENV):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def locked(tmp_path):
    write_key(tmp_path / "key", KEY, WORD)
    return tmp_path / "key"


def refused(path, match, word=WORD):
    with pytest.raises(KeyFileError, match=match) as e:
        read_key(path, lambda: word)
    said, cause = str(e.value), e.value.__cause__
    # Neither the key, in any writing, nor the password.
    for secret in (RAW.hex(), base64.b64encode(RAW).decode()[:20], base64.urlsafe_b64encode(RAW).decode()[:20], WORD):
        assert secret not in said and secret not in repr(cause)


def test_a_locked_key_opens_with_its_password_alone(locked):
    assert read_key(locked, lambda: WORD).public == KEY.public
    assert public_of(locked) == (KEY.public, True)
    assert locked.stat().st_mode & 0o777 == 0o600
    text = locked.read_text()
    assert base64.urlsafe_b64encode(RAW).decode()[:20] not in text and WORD not in text
    refused(locked, "wrong password", "correct horse batterz")
    refused(locked, "is locked", None)


def test_the_same_password_in_another_writing_of_its_letters(tmp_path):
    write_key(tmp_path / "key", KEY, "caf\u00e9 au lait, deux")
    assert read_key(tmp_path / "key", lambda: "cafe\u0301 au lait, deux").public == KEY.public


def test_any_change_of_the_file_is_noticed(locked):
    doc = json.loads(locked.read_text())
    other = KeyPair.generate().public
    flipped = ("A" if doc["locked"][0] != "A" else "B") + doc["locked"][1:]
    for change, match in (({"public_key": other}, "wrong password"), ({"locked": flipped}, "wrong password"), ({"version": 2}, "later release"),
                          ({"locked": "!"}, "damaged"), ({"nonce": ""}, "damaged"), ({"scrypt": None}, "damaged"), ({"public_key": 5}, "damaged"),
                          ({"scrypt": {**doc["scrypt"], "n": 2}}, "no release used"),
                          ({"scrypt": {**doc["scrypt"], "n": 2**40}}, "no release used")):  # which would take all memory
        locked.write_text(json.dumps({**doc, **change}))
        refused(locked, match)
    locked.write_text(json.dumps({k: v for k, v in doc.items() if k != "nonce"}))
    refused(locked, "damaged")
    locked.write_text(json.dumps(doc)[:-9])
    refused(locked, "not JSON")


@pytest.mark.skipif(os.name != "posix", reason="POSIX modes")
@pytest.mark.parametrize("mode", [0o640, 0o604, 0o660])
def test_a_file_that_others_can_read_is_refused_and_so_is_an_open_password_file(locked, mode, monkeypatch, tmp_path):
    locked.chmod(mode)
    refused(locked, "chmod 600")
    locked.chmod(0o600)
    word = tmp_path / "word"
    word.write_text(WORD + "\n")
    monkeypatch.setenv(PASSWORD_FILE_ENV, str(word))
    word.chmod(mode)
    with pytest.raises(KeyFileError, match="chmod 600"):
        KeyPair.load(locked)
    word.chmod(0o600)
    assert KeyPair.load(locked).public == KEY.public


def test_open_files_and_cometbfts_own(tmp_path):
    write_key(tmp_path / "open", KEY, None)
    KEY.save(tmp_path / "bare")
    (tmp_path / "cmt").write_text(json.dumps(CMT))
    (tmp_path / "cmt").chmod(0o600)
    for name in ("open", "bare", "cmt"):
        assert read_key(tmp_path / name, lambda: pytest.fail("not locked")).public == KEY.public
        assert public_of(tmp_path / name) == (KEY.public, False)
    doc = json.loads((tmp_path / "open").read_text())
    (tmp_path / "open").write_text(json.dumps({**doc, "public_key": KeyPair.generate().public}))
    refused(tmp_path / "open", "isn't the key's")
    for text, match in (("{}", "no key that dgi knows"), (base64.urlsafe_b64encode(RAW).decode()[:30], "damaged"), ("", "damaged"),
                        ("[1]", "damaged"), (json.dumps({"priv_key": {"type": "tendermint/PrivKeyEd25519", "value": base64.b64encode(RAW).decode()}}), "damaged")):
        (tmp_path / "bare").write_text(text)
        refused(tmp_path / "bare", match)


def test_cometbfts_file_is_refused_unless_all_of_it_is_one_keys(tmp_path):
    """CometBFT takes its public key from the last 32 bytes of the private one: with others there, it would vote as a validator
    that the ledger doesn't know (ADR 0020 §10.1)."""
    path, private = tmp_path / "cmt", base64.b64decode(CMT["priv_key"]["value"])
    other = base64.b64encode(bytes(range(32))).decode()

    def with_private(raw: bytes) -> dict:
        return {**CMT, "priv_key": {**CMT["priv_key"], "value": base64.b64encode(raw).decode()}}

    for wrong in (with_private(private[:32] + bytes(32)), with_private(private[:32] + bytes(range(32))), with_private(bytes(32) + private[32:]),
                  {**CMT, "pub_key": {**CMT["pub_key"], "value": other}}, {**CMT, "pub_key": {**CMT["pub_key"], "type": "x"}},
                  {**CMT, "pub_key": {}}, {**CMT, "address": "00" * 20}, {**CMT, "address": None},
                  *({k: v for k, v in CMT.items() if k != left_out} for left_out in ("address", "pub_key"))):
        path.write_text(json.dumps(wrong))
        path.chmod(0o600)
        refused(path, "don't belong together")
        with pytest.raises(KeyFileError, match="don't belong together"):
            public_of(path)


def test_no_file_is_overwritten_and_a_short_password_is_none(locked):
    before = locked.read_bytes()
    with pytest.raises(KeyFileError, match="exists"):
        write_key(locked, KeyPair.generate(), WORD)
    with pytest.raises(KeyFileError, match="at least"):
        write_key(locked.parent / "new", KEY, "short")
    assert locked.read_bytes() == before and not (locked.parent / "new").exists()


def test_the_command_makes_a_key_and_shows_the_public_part(tmp_path, monkeypatch, capsys):
    where = str(tmp_path / "k")
    monkeypatch.setattr("sys.stdin", open(os.devnull))  # noqa: SIM115 - nobody is there to ask
    assert main(["key", "new", where]) == 1 and "no password" in capsys.readouterr().err
    monkeypatch.setenv(PASSWORD_ENV, WORD)
    assert main(["key", "new", where]) == 0
    public = capsys.readouterr().out.strip()
    assert main(["key", "show", where]) == 0
    out = capsys.readouterr()
    assert out.out.strip() == public == KeyPair.load(tmp_path / "k").public and "locked" in out.err
    assert main(["key", "new", where]) == 1 and "exists" in capsys.readouterr().err
    assert main(["key", "new", where + "2", "--no-password"]) == 0
    assert public_of(tmp_path / "k2")[1] is False


@pytest.mark.skipif(os.name != "posix", reason="a terminal")
def test_a_person_types_the_password_twice_and_it_isnt_shown(tmp_path):
    def typed(*words: str) -> tuple[int, str]:
        ours, theirs = pty.openpty()
        run = subprocess.Popen([sys.executable, "-m", "dgi.cli", "key", "new", str(tmp_path / "k")], stdin=theirs, stdout=theirs, stderr=theirs,
                               start_new_session=True)
        os.close(theirs)
        said, left = b"", list(words)
        while True:
            try:
                said += os.read(ours, 1000)
            except OSError:  # the other end is closed
                break
            if left and said.rstrip().endswith(b":"):
                os.write(ours, left.pop(0).encode() + b"\n")
                said += b" "
                said = said.replace(b": ", b". ")
        code = run.wait(20)
        os.close(ours)  # only now: hanging up can kill a program that is still about to end
        return code, said.decode()

    code, said = typed(WORD, WORD + "!")
    assert code == 1 and "differ" in said and not (tmp_path / "k").exists()
    code, said = typed(WORD, WORD)
    assert code == 0 and WORD not in said and read_key(tmp_path / "k", lambda: WORD).public in said
