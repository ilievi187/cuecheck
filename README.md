# CueCheck

An offline, dependency-free subtitle checker for editors preparing SRT files for upload. It checks files without changing them, sending them anywhere, or launching a network service.

## Quick start

Requires Python 3.9 or later.

```sh
python3 cuecheck.py subs.srt
python3 cuecheck.py subs.srt --strict --max-cps 18 --max-line 42
python3 cuecheck.py subs.srt --json
python3 -m unittest discover -s tests -v
```

Reads UTF-8 SubRip files, including BOM and CRLF line endings. Reports the line of malformed or out-of-order timings, invalid cue lengths, collisions, empty text, long lines and high reading speed. Inline style tags do not count toward line length; readings use Unicode code points, not rendered pixel width. Defaults (20 characters/second, 42 per line) are adjustable suggestions, not rules for a particular broadcaster.

Exit codes: **0** clean or warnings only, **1** validation errors (or any warning under `--strict`), **2** input or CLI failure. JSON output contains one object per issue; it does not include subtitle dialogue. VTT and automatic rewriting are outside this prototype.

## Support

If this project saves you time, you can [buy me a coffee](https://buymeacoffee.com/aurorauap) to support its development.

## License

[MIT](LICENSE).
