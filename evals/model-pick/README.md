# Model pick (ticket 16)

Six saved-style card prompts on the practice project, used to choose the free OpenCode model for sessions under
test: every candidate runs each once and is scored on card-checker passes (no judge items, so no judge calls).
One is a multi-line paste (`pick-paste`), one is Chinese (`pick-chinese`). Every card is expected as shape 4,
the only shape on this branch; tickets 17 and 19 add the shapes, so update `expect.json` when they land.

    python tests/eval_cards.py evals/model-pick --runs 1 --model opencode/<model>
