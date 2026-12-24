# Contributing

Bug reports with steps to reproduce are welcome, and so are small pull requests. For a larger change, please open an
issue first.

## Setup

```
git clone https://github.com/bpalazhevych/thermal-gate
cd thermal-gate
python -m venv .venv
.venv/bin/python -m pip install -e . pytest ruff      # Windows: .venv\Scripts\python
.venv/bin/python -m pytest
.venv/bin/python -m ruff check .
```

## Rules

- A bug fix comes with a test that fails without it.
- No mocks of our own modules. Inject the clock or the reader instead.
- The package has no runtime dependencies. Please keep it that way.
- Write only what you verified. If you could not test a platform, say so in the pull request.
- AI-assisted contributions are fine. You are responsible for the code, so read and test it before you submit it.

By contributing you agree that your work is published under the MIT licence.

Be polite and stay on the subject. Maintainers may close or lock threads that are not.
