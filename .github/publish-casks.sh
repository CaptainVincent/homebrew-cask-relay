#!/usr/bin/env bash
# Run only on the maintenance runner's default-branch checkout.
set -euo pipefail
[[ $(git rev-parse HEAD) == "$GITHUB_SHA" ]]
git diff --cached --quiet || { echo 'Unexpected staged changes'; exit 1; }
decision=$(python3 -m cask_relay policy)
echo "$decision"
[[ $(jq -r .publishable <<<"$decision") == true ]]
git diff --quiet && exit 0
automatic=$(jq -r .automatic <<<"$decision")
if git diff --quiet -- Casks; then
  automatic=false
fi
python3 -m unittest discover -s tests
git add -u -- Casks source-lock.json
tree=$(git write-tree)
git config user.name 'github-actions[bot]'
git config user.email '41898282+github-actions[bot]@users.noreply.github.com'
gh auth setup-git

# Only reuse same-repository, bot-only update PRs. Never check out their code.
open=$(gh pr list --state open --base "$DEFAULT_BRANCH" --limit 1000 \
  --json number,author,headRefName,headRefOid,isCrossRepository,isDraft \
  --jq '.[] | select(.author.login == "app/github-actions" and .isCrossRepository == false and (.headRefName | test("^automation/casks-[0-9]+-[0-9]+$"))) | [.number,.headRefName,.headRefOid,.isDraft] | @tsv')
parents=(-p "$GITHUB_SHA")
sha=''
if [[ -n "$open" ]]; then
  [[ "$open" != *$'\n'* ]] || { echo 'Multiple update PRs; review manually'; exit 1; }
  read -r number branch previous draft <<<"$open"
  [[ "$draft" == false ]] || { echo 'Update PR is a draft'; exit 1; }
  git fetch origin "refs/heads/$branch"
  [[ $(git rev-parse FETCH_HEAD) == "$previous" ]]
  authors=$(gh api --paginate "repos/$GITHUB_REPOSITORY/pulls/$number/commits" \
    --jq '.[] | [.author.login,.committer.login] | @tsv' | sort -u)
  [[ "$authors" == $'github-actions[bot]\tgithub-actions[bot]' ]] || { echo 'Non-bot edits; review manually'; exit 1; }
  if git merge-base --is-ancestor "$GITHUB_SHA" "$previous"; then
    parents=(-p "$previous")
    if [[ $(git rev-parse "$previous^{tree}") == "$tree" ]]; then
      sha=$previous
    fi
  else
    parents+=(-p "$previous")
  fi
else
  branch="automation/casks-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
fi

# Use exactly the freshly validated tree, preserving prior history by fast-forward.
if [[ -z "$sha" ]]; then
  sha=$(git commit-tree "$tree" "${parents[@]}" -m 'Update selected casks from official sources')
  git push origin "$sha:refs/heads/$branch"
fi
if [[ -z "$open" ]]; then
  gh pr create --base "$DEFAULT_BRANCH" --head "$branch" --title 'Update selected casks' \
    --body 'Routine updates merge after Checks. Other recipe changes require owner review. No applications were installed.'
fi
printf 'branch=%s\nsha=%s\nautomatic=%s\n' "$branch" "$sha" "$automatic" >> "$GITHUB_OUTPUT"
