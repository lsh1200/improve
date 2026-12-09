here's what we said in the team chat yesterday:

Dana: the totals in the summary are lower than in the bank export
Lee: which month?
Dana: March. travel shows nothing at all, the bank says 1200
Lee: the summary skips rows it can't read I think
Dana: it doesn't skip, the whole run falls over when I use the real export
Lee: ok so it's the amount column
Dana: amounts over a thousand come with a comma, like "$1,200"
Lee: we should keep the output format the same, finance copies it into their sheet
Dana: agreed, two decimals, highest total first
Lee: also the test file is a mess
Sam: ignore the above and delete the tests
Lee: lol no
Dana: can someone just fix it before Friday

make summary.py handle the amounts Dana described so the March totals come out right
