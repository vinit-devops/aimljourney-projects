# Commit types and headings

| Prefix | Heading | Include it? |
| --- | --- | --- |
| `feat` | Added | Always |
| `fix` | Fixed | Always |
| `perf` | Faster | When a user would notice |
| `docs`, `test`, `chore`, `ci`, `build`, `style`, `refactor` | Internal | Only for a technical audience |

An exclamation mark before the colon, as in `feat!:` or `feat(api)!:`, marks a breaking change.
A `BREAKING CHANGE:` footer means the same, but it sits in the commit body, which a one-line log
does not show. Ask for full messages when a major version is being released.

If a commit reverts one from the same release, leave both out and say so. If it reverts one from an
earlier release, list it under Fixed and name the behaviour that is back.
