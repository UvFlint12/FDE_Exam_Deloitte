# Live weights: Design

Approved by the repository owner on 2026-12-30, after trying a working mockup.

**Why:** the weights are the most debatable part of the score. An investor should be able to test other priorities and see what changes, without asking a new question each time.

## Approaches

| Option | Good | Bad |
|---|---|---|
| **Sliders on the ranking, the server ranks again (chosen)** | One formula, already tested. 4 to 8 ms, no AI, no cost | Needs one small endpoint |
| Calculate in the browser | Slightly faster | The formula would exist twice and could drift apart |
| A separate page for exploring | More room | Pulls the figures away from the answer that explains them |

## Decisions

- **Four sliders** on the evidence of every ranking answer. The percentages come from the server and always add up to 100. The weights shown are exactly the weights used.
- **Moving a slider** changes the score, the rank and the order of the rows, and shows the change against the standard weights.
- **The recommendation always uses the standard weights,** in the chat too. Otherwise anyone could turn an airport into a "Strong candidate" by choosing the right weights. A growth-only ranking did this to Akron, which expects 17,000 added passengers by 2035.
- **The written answer stays as it is,** and a note says so. "Explain this ranking" sends the chosen weights to Claude as a normal question, which counts toward the daily budget.

**Not included:** sliders on comparisons, saved weights.

## Other fixes, found by test questions that ChatGPT wrote

- A ranking names the airports with partial data, also when they are not in the visible rows.
- The top long-haul destinations show their number of flights, because some have only a few in a year.
