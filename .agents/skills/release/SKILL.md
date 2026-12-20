---
name: release
description: Prepare and publish a Calculon release only when the user explicitly asks to ship one.
---

# Release Calculon

A release request authorizes you to commit pending work, sign the tag and
push `main` and the tag to `origin`.
Follow the user's approval rules for GitHub access, downloads and publication.
Stop if a check fails or you can't verify a signature. Never move a tag or
rewrite history. Manual workflow runs produce test builds only.

## Prepare main

1. Run `git fetch origin`. Check that you're on `main` and it contains every
   commit on `origin/main`. Commit pending work under the user's Git rules.
   Ask if you're unsure what belongs in the release. Leave agent settings
   and skills out unless the user asks to include them.
2. Find the previous release with `git describe --tags --abbrev=0 --match 'v[0-9]*'`.
   Check the README and both help sheets against the changes since that tag.
   Add any missing instructions or examples.
3. Use the requested version. If the user gave none, increase the major version
   for a breaking change (`!` or `BREAKING CHANGE`), the minor version for a new
   feature, or the patch version otherwise. Explain your choice and check that
   the `vX.Y.Z` tag is unused.
4. Check that no tracked files have uncommitted changes. Run
   `git log --format='%h %G? %s' <previous-tag>..HEAD`. Every commit must show
   `G` for a good signature.

## Sign and push

Set `version` to the number without the `v` prefix and `tag` to `v$version`.
Use `summary` for a short description of what changed. Tag the verified
tip of `main` directly.

```bash
git verify-commit HEAD &&
  git tag -s -u '0x5CAFBA6459067347!' -m "$tag" -m "$summary" "$tag" HEAD &&
  git verify-tag "$tag"
```

Confirm both signatures belong to `0xC00C0F0D647BD3C6`, then run
`git push --atomic origin main "refs/tags/$tag"`.

## Verify the archives and sign the checksums

CI checks the locked dependencies, runs Ruff and pytest and tests each
unpacked app. Find the run for this tag with
`gh run list --workflow build.yml --event push --commit "$(git rev-parse HEAD)"`.
Match the tag name as well as the commit if several runs share the same commit.
Wait for it with `gh run watch <id> --exit-status`. If it fails, report which
step failed and leave the tag in place.

Set `scratch` to a new empty directory. Download the files with
`gh run download <id> -n "calculon_$version" -D "$scratch"`. Never run the
downloaded apps. Check that `SHA256SUMS` lists exactly the
[four archives](../../../README.md#install) for this version. Copy those
archives and `SHA256SUMS` into a new `dist/$tag/` directory.

Run these commands in `dist/$tag/`. Check that the signature belongs to the
same key you used for the tag.

```bash
sha256sum --strict -c SHA256SUMS &&
  gpg --local-user '0x5CAFBA6459067347!' --armor --detach-sign SHA256SUMS &&
  gpg --verify SHA256SUMS.asc SHA256SUMS
```

## Publish with approval

Write `RELEASE_NOTES.md` beside the archives. Start with any breaking changes
and what users need to do. Summarize what's new, fixed or gone since the last
tag. Mention dependency or packaging changes that affect users. Link to the
installation and verification steps in the tagged README and the GitHub
comparison with the previous tag, if available.

Show the notes. Unless the user already chose, ask whether to publish,
save a draft or keep the files local. For an approved release or draft,
run these commands in `dist/$tag/`. Add `--draft` for a draft.

```bash
gh release create "$tag" --verify-tag --title "Calculon $tag" \
  --notes-file RELEASE_NOTES.md *.tar.gz *.zip SHA256SUMS SHA256SUMS.asc
gh release view "$tag" --json url,isDraft,assets
```

Check that GitHub shows all six files and the draft status matches the user's
choice. Report the tag, the CI and signature results, and the release URL or
local directory. Mention any steps you skipped.
