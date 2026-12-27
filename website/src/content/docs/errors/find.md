---
title: Find your error
description: Every NICK error, with what it means and how to fix it.
---

Look for the code in the first line of the message, such as `NICK-E001`. If you’re new to error messages, [lesson 5](../../start/read-an-error/) shows how to read one.

## You used something too early

| Code | What went wrong | Usual fix |
| --- | --- | --- |
| [E001](../e001/) | You trade before you know the answer | `execute_at price(next_open)` |
| [E002](../e002/) | It reads a later day | `x[1]` instead of `x[-1]` or `future` |
| [E003](../e003/) | It uses the whole history, future included | `sma`, or another `rolling_` or `expanding_` function |
| [E004](../e004/) | The window reaches into the future | remove `center = true` |
| [E005](../e005/) | Your `@` label is too early | change or remove the label |
| [E009](../e009/) | A signal needs itself to work itself out | use `[1]` |
| [E010](../e010/) | A gap is filled from a later day | `ffill(x)` |
| [E011](../e011/) | It uses a week or month before it’s over | remove `align = "start"` |

## The data knows too much

| Code | What went wrong | Usual fix |
| --- | --- | --- |
| [E006](../e006/) | The numbers were changed later | `close` or `fundamentals` |
| [E007](../e007/) | The date isn’t when it was published | `known_at(report_date)` |
| [E008](../e008/) | You’re using today’s list of stocks in the past | `NIFTY50_PIT` |

## Something is typed wrong

| Code | What went wrong |
| --- | --- |
| [E100](../typing/#e100-unknown-name) | NICK doesn’t know this word |
| [E101](../typing/#e101-wrong-number-of-things-in-the-brackets) | A function got too many or too few things |
| [E102](../typing/#e102-the-wrong-kind-of-value) | A number where yes or no belongs, or the reverse |
| [E103](../typing/#e103-must-be-a-fixed-number) | Something that must be fixed changes every day |
| [E104](../typing/#e104-written-twice) | The same name or line appears twice |
| [E105](../typing/#e105-something-is-missing) | A needed line isn’t there |
| [E106](../typing/#e106-nick-cant-read-this-part) | NICK can’t read this part |
| [E301](../typing/#e301-buy-and-sell-on-the-same-day) | A buy and a sale fired on the same day |

## Warnings

| Code | What it means |
| --- | --- |
| [W001](../typing/#w001-a-problem-you-accepted) | You accepted a problem with `allow` |
| [W002](../typing/#w002-never-used) | You wrote something that’s never used |
