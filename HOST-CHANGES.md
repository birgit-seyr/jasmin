# Changes for a host application

What a host application that installs jasmin as a package, and syncs its own
delivery stations, share types and amounts into it, has to do to move to a
release: dependencies to add, settings to set, calls of the sync to adapt. One
section per release tag that needs something (`vYYYY.MM.DD`, cut with `make
release`); work not yet released collects under `Unreleased`. A release without
a section here needs nothing beyond updating the package. What users of jasmin
notice is in `CHANGELOG.md`.

## Unreleased

- Add `nh3 >= 0.3.8` to the dependencies of the package. jasmin cleans the
  HTML of its e-mails to resellers with it, and the e-mail modules don't
  import without it.
