# Releasing

## Build and test

In a virtual environment, install the build tools and validate both
distributions.

```sh
python -m pip install build twine
python -m unittest discover -s tests -v
python -m build
python -m twine check --strict dist/*
```

The build produces a universal wheel and a source distribution in `dist/`.
Review their contents before release. Both should contain only public
project files and generated metadata. Test installation using a fresh
virtual environment and run `stb-tool --version`.

## GitHub and PyPI

1. Confirm release attribution and run the test suite, including the native
   Familienbande fixture.
2. Push to the public GitHub repository and check the CI run. Enable a
   GitHub Actions environment named `pypi` and restrict it to release tags
   if repository settings allow it.
3. On PyPI, configure a [pending trusted publisher](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/)
   for `stb-tool`. Supply the GitHub owner, repository, workflow filename
   `publish.yml`, and environment `pypi`. A pending publisher does not
   reserve the name. Use an existing project's trusted publisher settings
   for subsequent configuration changes.
4. Update `stb_tool.__version__`, the README title, and the changelog
   together for a new version. Publish a GitHub release with the matching
   tag, for example `v0.1.1`. Select the existing tag if it has already been
   pushed. The workflow runs CI, verifies the tag against
   the built package, tests both distributions, then uploads them to PyPI
   using OpenID Connect.

Check the uploaded version with `pipx install stb-tool` and
`stb-tool --version`.
