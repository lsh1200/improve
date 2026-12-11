/improve · Just do it (4) · runner-up: none · Skill: none (built-in)

Why: No signal row fits a plain request to add a README section, so the default shape applies. Assumed: the reader has just run `python -m csvsummary data/orders.csv` and wants to know what each printed line means; "summary" means that printed output, not the `build_summary` function; the section goes in README.md, is short, and matches the README's plain voice. Looked up: README.md, csvsummary/report.py, csvsummary/cli.py, csvsummary/stats.py, csvsummary/load.py.

You want: Add a short section to README.md that explains each line the summary command prints (Orders, Revenue, Median order, By region, By product), with the wording and edge cases taken from the code.

Rewrite
> Goal: README.md has a short new section, in plain sentences like the README's first paragraph, that tells a reader what each line printed by `python -m csvsummary data/orders.csv` means: Orders, Revenue, Median order, By region and By product.
>
> Known: The lines are built in csvsummary/report.py, lines 12–21. Orders counts the rows left after `dedupe_orders` in csvsummary/load.py (lines 19–33) drops repeated order_id values and keeps the first. Revenue is the sum of qty × unit_price over those orders, and Median order is the median of each order's qty × unit_price (csvsummary/stats.py lines 4–26), averaging the two middle values when the count is even. The By region lines cover only North, South, East and West, in that order, and show 0.00 for a region with no orders (csvsummary/report.py lines 5, 17–18). Region is not stripped when read (csvsummary/load.py line 12), so a region spelled "North " with a trailing space adds to Revenue but shows as 0.00 on the North line. By product lists each product found, sorted alphabetically (csvsummary/report.py lines 20–21). Amounts show two decimals.
>
> Constraints: Name no currency in the section; the code never says which one unit_price is in.
>
> Be empirical: base each claim on something you ran or read, and show it.
>
> Done means:
> - Each line the command prints (Orders, Revenue, Median order, By region, By product) has its own explanation in the new section, checked by running `python -m csvsummary data/orders.csv` and reading the section.
> - `git status --short` lists README.md as the only changed file, and `git diff --numstat README.md` shows 0 deleted lines.
> - The new section is 20 lines or fewer.
>
> Proof to show: the new section, the `git diff` of README.md, and the command output beside it.
>
> Possible lead: none.

Bold
> Goal: README.md explains every line of the summary, and each explanation matches a real run.
> Ambition: certainty: sentences written → every sentence checked against the output of a real run.
> Done means: each summary line named in README.md appears in `python -m csvsummary data/orders.csv` output as
> described, and `git diff --stat` lists only README.md.

Reply: 1 Run · 2 Run bold · 3 Edit · 4 Cancel · or type a change