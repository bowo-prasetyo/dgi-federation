# 1. Encoding, hashes, keys and signatures

Everything that is hashed or signed is first written as bytes in exactly one way. This page says how.

## 1.1 Canonical JSON

A value is null, `true`, `false`, a whole number, a string, a list, or an object whose keys are strings. **There are no
other numbers:** `1.0`, `1e3` and `NaN` are refused. Its canonical encoding is JSON in UTF-8 with these rules:

1. An object's keys are in order of their Unicode code points. Each key appears once. (RFC 8785 sorts by UTF-16 units,
   which differs for characters above U+FFFF. This protocol doesn't.)
2. No whitespace outside strings: the separators are `,` and `:`.
3. A whole number is in decimal digits, with `-` in front if it is negative, no `+`, no leading zero, and never `-0`.
4. In a string, `"` and `\` are written `\"` and `\\`. The characters U+0008, U+0009, U+000A, U+000C and U+000D are written
   `\b`, `\t`, `\n`, `\f`, `\r`. Every other character below U+0020 is written `\u00xx` with small hex digits. Every other
   character is written as itself, `/` and U+007F included.
5. A string that has no UTF-8 encoding (a lone surrogate) has no canonical encoding.

**What comes from others** is accepted only if its bytes are exactly the canonical encoding of what they decode to. Two
limits apply while reading, and every node must apply the same ones, since one that accepts more would accept another block:

- **Depth:** lists and objects nest at most **32** levels; `[]` is one level. Brackets inside strings don't count. A reader
  must not fail earlier than that, and has to refuse the rest.
- **Length of a number:** at most **4,300** digits, without the sign. (This is what the Python of the reference
  implementation reads. Numbers have no other bound, so use a type that holds such a number.)

## 1.2 Hashes

`H(x)` is SHA-256. A hash is written as the text `sha256:` and 64 small hex digits. `hash_value(v)` is the hash of `v`'s
canonical encoding. Where this description says *the 32 bytes* of a hash, it means the digest itself.

`sha256:` and 64 zeros is the **zero hash**. It stands for "no block before this one" and "no entry before this one".

A **document** that an operation names by its hash (a report, a constitution, evidence) is hashed as the bytes of its file.

## 1.3 Keys

All keys are Ed25519 (RFC 8032). A public key is written as `ed25519:` and the 32 bytes in base64url without padding: 43
characters. **Only the canonical spelling is accepted:** the URL-safe alphabet, no `=`, and the two unused bits of the last
character zero. So two texts name the same key exactly if they are equal, and keys are compared as texts.

A signature is its 64 bytes in base64url without padding, in the canonical spelling too: 86 characters.

A validator's **address** is the first 20 bytes of `H(the 32 bytes of its key)`, as 40 capital hex digits. This is CometBFT's.

## 1.4 Signatures

What is signed is never the bare body. The message is

```
"DGI-SIG-v0" 00 network_id 00 purpose 00 canonical_json(body)
```

with one zero byte at each `00`. `network_id` is the network's name (CometBFT's chain id). `purpose` says what the signature is
for, usually the operation's name. Neither holds a zero byte. So a signature can't be used on another network, or for
anything else. The pages name the purpose of every signature as `purpose`, and a key's holder as the signer.

**A proof of possession** is a second signature, by a key that an operation introduces. It shows that whoever registers the
key holds it. Its purpose is the operation's name followed by `/proof-of-possession`, over the same body, unless a page says
otherwise.

Verification is strict about form and ordinary about the curve: a key or signature that isn't a canonical text is wrong, and
the rest is as OpenSSL's Ed25519 decides it. **Two implementations of Ed25519 can disagree** on signatures that no honest
signer makes: on points of small order, and on whether the equation is checked with the cofactor. OpenSSL checks it without the
cofactor and refuses `S` at or above the group order. An implementation has to decide such cases alike, or it can split
from the others over one signature made on purpose.

## 1.5 Names

An identifier is 1 to 128 characters: ASCII letters, digits, `.`, `_`, `:` and `-`, the first a letter or a digit. Names of
operators, nodes, requesters, suppliers, checkers, gateways, tasks and workflows are identifiers.
