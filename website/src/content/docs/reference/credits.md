---
title: Where the idea comes from
description: The research behind NICK, and who made what.
---

## The main idea

NICK’s check is built on a paper by Fonseca (2026), [*Look-Ahead-Freedom as Temporal Non-Interference*](https://arxiv.org/abs/2607.04958). It gives every value a type that says when the value becomes known, and proves that a strategy which follows the rules can’t depend on the future.

NICK takes that idea and builds a complete strategy language and a backtester around it.

## Also important

- Tu, Xiang and Huang (2026), [*Adjustment-Anchor Dependence in Formulaic Alpha Languages*](https://arxiv.org/abs/2611.07751), on why adjusted prices leak the future.
- Robert Nystrom, [*Crafting Interpreters*](https://craftinginterpreters.com), a friendly book about building a language.
- [vishalvx/nifty-indices-datasets](https://github.com/vishalvx/nifty-indices-datasets), the history of which companies were in the NIFTY 50.

## Go deeper

These are on GitHub, and they’re more technical:

- [The exact rules of the language](https://github.com/Samarthpande1510/NICK/blob/main/docs/spec.md)
- [The proof that an accepted strategy can’t look ahead](https://github.com/Samarthpande1510/NICK/blob/main/docs/soundness.md)
- [How NICK was tested, and what we found](https://github.com/Samarthpande1510/NICK/blob/main/benchmarks/README.md)

NICK and the pictures on this site were made by Samarth. The code is free software under the [GNU AGPL](https://github.com/Samarthpande1510/NICK/blob/main/LICENSE). You can use it, change it and share it, but if you share a changed version you have to share its code too. The strategies you write are yours.
