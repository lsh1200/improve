# Compare model behavior

Run the same six synthetic requests on each candidate. The runner checks both the interpretation and the confirmed review, including one multi-line paste and one Chinese request. No judge calls for this set. Inspect the actual prompts before choosing a model. A format pass does not establish quality.

```bash
python tests/eval_cards.py evals/model-pick --runs 1 --model opencode/<model>
```
