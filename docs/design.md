# Design notes

The dashboard, the PNG charts and the Quick pack PDF share one look. It is a plain, calm ops tool: dark slate text on white and very light gray, one blue accent, and clear green, amber and red for status.

The values live in one file, `src/dispute_triage/theme.py`. The HTML page, the charts and the PDF all read from it. A test checks that this page lists every color in that file.

## Fonts

| Use | Stack |
| --- | --- |
| Text | `Inter, ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif` |
| Ids and evidence | `ui-monospace, "SF Mono", SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace` |

Nothing is downloaded. If Inter is installed on the computer it is used. If not, the system font is used. The PDF uses Inter when matplotlib can find it, and DejaVu Sans if not.

## Palette

| Name | Hex | Use |
| --- | --- | --- |
| Ink | `#0f172a` | Titles, big numbers, table header in the PDF |
| Text | `#1e293b` | Body text |
| Muted | `#64748b` | Labels, captions, axis text |
| Subtle | `#94a3b8` | Second chart series, footers, disabled text |
| Line | `#e2e8f0` | Borders and grid lines |
| Line strong | `#cbd5e1` | Inputs and table header border |
| Background | `#f8fafc` | Page background |
| Surface | `#f1f5f9` | Table header, zebra rows, chips |
| Card | `#ffffff` | Cards, charts, tables |
| Accent | `#1d4ed8` | The one accent: bars, links, active tab, focus ring |
| Accent dark | `#1e3a8a` | Reserved for hover and pressed states |
| Accent soft | `#eff6ff` | Selected row, light heat map cells |
| Success | `#15803d` | Match, accepted, fixed by retry |
| Success soft | `#f0fdf4` | Success pill background |
| Warning | `#b45309` | Sent to a person, mock banner |
| Warning soft | `#fffbeb` | Warning pill and banner background |
| Danger | `#b91c1c` | Miss, error, review threshold line |
| Danger soft | `#fef2f2` | Danger pill background, light miss cells |

## Decision colors

Each decision has one fixed color. It is the same in the pills, the charts and the PDF.

| Decision | Hex |
| --- | --- |
| auto_credit | `#15803d` |
| request_info | `#1d4ed8` |
| human_review | `#b45309` |
| escalate_fraud | `#b91c1c` |
| deny_with_reason | `#475569` |

A decision that a different policy adds gets one of these extra colors: `#0f766e`, `#6d28d9`, `#0e7490`, `#a16207`, `#be185d`.

## Layout rules

- The page has a sticky top bar with links to each section, then a run header, eight key number cards, and sections for decisions, rules, checker, cost and latency, and cases.
- The run header shows run id, model, Region, date, mode (tools on or no tools) and backend. A Region that the run did not record shows as "Not recorded". It is never guessed.
- One accent color. Status colors are only used to say something about status.
- Cards have a 1 px border, a 10 px corner radius and a very light shadow. Spacing uses steps of 4 px.
- Charts have no title inside the HTML page, because the card shows it. The PNG files keep their titles.
- No emoji, no logos, no images in the page. Everything works offline.
- Case rows expand to show the customer text, the merchant evidence, the lookup evidence, the extracted facts, the model reason and the checker result.
- Old runs that lack a column still render. Missing values show as "n/a" or "Not recorded".

## The interactive app

The Streamlit app uses the same palette, the same font and the same decision colors as the dashboard. The theme file `.streamlit/config.toml` and the command line theme flags are both made from `theme.py`.

### Rule trace

The trace on the Try a case page lists the rules in policy order, one card each, joined by a vertical line. A step has one of three states.

- pass: the rule matched and decided the case. The marker is a green check and the card has an accent border.
- fail: the rule was checked and did not match. The marker is a red cross. Each condition shows its actual value.
- skip: an earlier rule decided, so the rule was not needed. The marker is a dashed circle and the card is dimmed. A note says "would also match" when it did.

States use color and a symbol, so they do not depend on color alone.

### Layout rules

- Pages use a wide layout with a sidebar for the page list and the Runs folder.
- Charts sit in bordered cards. A click on a chart changes the filters under Cases.
- The mock banner shows on every page that shows a mock run.
- Live mode shows its setup steps instead of a broken button when AWS is not set up.

## Checker retry

The retry tells Ergo that its decision does not match the policy rules. It shows Ergo's own decision, the judgment facts with their quotes, and the structured facts. It does not say what the rules decided or which rule decided. Ergo has to read the policy again and decide for itself.

Why: a retry that names the rules' decision lets the model copy it instead of checking the policy. A model comparison with the checker run both ways, on 74 synthetic cases (40 original and 34 holdout), showed this. With the answer in the retry, weaker models scored much higher than without it: Mistral Large 3 went from 90.5% to 100%, Nova 2 Lite from 77.0% to 96.0%, DeepSeek V3.2 from 74.3% to 91.9%, and Qwen3 32B from 83.8% to 96.0%. The stronger models were unchanged. So the score with the answer in the retry measured copying, not judgment. The rules' decision is still saved and shown to people, in the `rule_decision` and `rule_id` columns and in the app.
