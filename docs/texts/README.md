# Texts for a first network: drafts

A network's genesis names three texts by their hashes: [a constitution](constitution.md), [what is asked of a member](member-criteria.md) and [what is asked of a validator](validator-criteria.md). It also names a document that says who starts the network, and why.

**These are drafts ([ADR 0020](../decisions/0020-a-public-federation.md) §3.3 item 16). Nobody has decided on them.** The people who start a network decide on its texts, change what they don't agree with, and sign the result. Nobody is bound by a draft. Whoever starts a public network should also ask a lawyer: these texts were written by an engineer's tool, and they aren't legal advice.

Each text says what the software does by itself, and what only people can do. A promise that nothing enforces is marked as one.

- A place in square brackets has to be filled in.
- The numbers are those of the [example of choices](../join/genesis-choices.example.json), at one second a block. Real blocks take longer. `dgi genesis check --block-ms` gives the days for the time that was measured. **If your genesis has other settings, change the text.**
- One changed letter gives another hash. Publish the files as they are, in more than one place.

[Starting a network](../join/starting-a-network.md) says how the signatures are collected.
