# Reloading and deleting data

If the collector has an `output_paths` function, there are two ways to change data that's already been collected. Use the same config as the running collector:

```
my-collector --config config.json --recollect <SEQUENCING_RUN_ID> [<SEQUENCING_RUN_ID> ...]
my-collector --config config.json --delete <SEQUENCING_RUN_ID> [<SEQUENCING_RUN_ID> ...] --reason "Sample swap"
```

| Request | What happens |
|---|---|
| `--recollect` | The sequencing run's data is deleted, and it's collected again straight away. If its analysis isn't ready to collect, the existing data is kept until it is |
| `--delete` | The sequencing run's data is deleted, and it isn't collected again. Use `--recollect` to undo this |

`--delete` lists what will be deleted and asks for confirmation, unless you add `--yes`.

The command only writes a file to `<output_dir>/requests/`. The collector does the rest, so it's safe to use while a scan is in progress.
A collector that's waiting for its next scan starts one within a few seconds. If it isn't running, requests are handled when it's next started.
In the middle of a scan, `--delete` is handled after the current sequencing run, and `--recollect` at the start of the next scan, which starts right after.

Anyone who can write to `<output_dir>/requests/` can make requests. The files in it include the username and reason, so if your site serves all of `output_dir`, they're visible there.
