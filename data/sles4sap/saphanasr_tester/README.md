# saphanasr_tester_run.py

`saphanasr_tester_run.py` runs cases of [SAPHanaSR-tester](https://github.com/SUSE/SAPHanaSR) in sequence against one HANA cluster and writes a JUnit report.

For each case, the script starts `SAPHanaSR-testCluster`, applies a time limit and records the result. It does not install the tester and it does not change the configuration of the cluster.

The script is one file. It uses only the Python standard library and has no dependency on the other code of this repository: you can copy the file to a different machine and run it there.

## Requirements

On the machine that runs the script:

- Python 3.6 or newer.
- SAPHanaSR-tester: the program `SAPHanaSR-testCluster` must be in the `PATH`.
- SSH access to each cluster node, by the name of the node, without a password. The tester cannot use a key file: use a default key (`~/.ssh/id_*`) or an SSH agent. The host key of each node must be in `~/.ssh/known_hosts`.
- A properties file for the tester. This is an example:

  ```json
  {
      "sid": "HA1",
      "instNo": "00",
      "mstResource": "mst_SAPHanaCtl_HA1_HDB00",
      "clnResource": "cln_SAPHanaTpg_HA1_HDB00"
  }
  ```

  `mstResource` is the name of the promotable SAPHanaController resource in the cluster. `clnResource` is the name of the SAPHanaTopology clone. Refer to the man page `SAPHanaSR-tester(7)`.

Do not run the script on a cluster node: some cases stop or restart a node.

The cluster must be in a correct state and must have the configuration that the cases expect. Refer to [Cases](#cases).

## Usage

The SSH user is `root`:

```shell
./saphanasr_tester_run.py --nodes node01 node02 --properties properties.json \
    --results-dir results --cases nop,kill_prim_inst
```

The SSH user is not `root` and uses `sudo` on the nodes:

```shell
./saphanasr_tester_run.py --nodes vmhana01 vmhana02 --user cloudadmin --sudo \
    --properties properties.json --results-dir results --cases nop,kill_prim_inst
```

The script prints one line when a case starts and one line when it ends. The output of the tester is in the results directory.

Ctrl-C or the signal `SIGTERM` stops the case that runs. The script then writes the report and ends.

## Options

| Option | Default | Description |
| --- | --- | --- |
| `--nodes NODE [NODE ...]` | none, required | Names of the cluster nodes |
| `--cases A,B,C` | none, required | Names of the cases, run in this sequence |
| `--user USER` | default of the tester (`root`) | SSH user on the nodes |
| `--sudo` | off | The SSH user runs the commands on the nodes with `sudo` |
| `--results-dir DIR` | `/tmp/saphanasr-tester-results` | Directory where the tester runs and where all the result files are. The script creates it |
| `--properties FILE` | `properties.json` in the results directory | Properties file of the tester |
| `--tests-dir DIR` | `/usr/share/SAPHanaSR-tester/json` | Directory of the case suites |
| `--suite NAME` | `angi-ScaleUp` | Directory of the case files in the tests directory |
| `--case-timeout SEC` | `3600` | Time limit for one case. At the limit, the script stops the tester |
| `--pause SEC` | `120` | Time between two cases |
| `--continue-on-fail` | off | Run the remaining cases after a case that did not pass |
| `--config FILE` | none | JSON file with values for the other options |

A case name is the name of a file `<tests-dir>/<suite>/<case>.json`.

### Config file

The config file is a JSON object. A key is the name of an option, with `_` in place of `-`. An option on the command line has priority over the config file.

```json
{
    "nodes": ["vmhana01", "vmhana02"],
    "user": "cloudadmin",
    "sudo": true
}
```

```shell
./saphanasr_tester_run.py --config runner.json --cases nop,kill_prim_inst
```

### Clusters of qe-sap-deployment

For a cluster that [qe-sap-deployment](https://github.com/SUSE/qe-sap-deployment) deployed, the playbook `saphanasr-tester-prepare.yaml` of that project does the preparation. It sets the cluster configuration that the cases expect, installs the tester, and writes `properties.json` and the config file `runner.json` to the results directory. Refer to the [playbook documentation](https://github.com/SUSE/qe-sap-deployment/blob/main/docs/playbooks/README.md).

```shell
./saphanasr_tester_run.py --config /tmp/saphanasr-tester-results/runner.json --cases nop,kill_prim_inst
```

## Results

All the files are in the results directory.

| File | Content |
| --- | --- |
| `junit-saphanasr-tester.xml` | The report of the run |
| `<case>.log` | The log of the tester. The tester adds to a file that is there from an earlier run |
| `<case>.json` | The result of the tester: status, runtime and steps. It is missing when the tester did not end the case |
| `<case>.out` | The standard output and the standard error of the tester |

The report has one test suite, `saphanasr_tester`, with one test case for each case:

- A case that did not pass has a `failure` element with the return code of the tester and the names of the failed steps. The return code is `timeout` when the script stopped the tester at the time limit, and `interrupted` when a signal stopped the run.
- A case that did not run has a `skipped` element.

The script also writes the report when a case fails and when a signal stops the run.

| Exit code | Meaning |
| --- | --- |
| 0 | All the cases passed |
| 1 | A case did not pass, or a signal stopped the run |
| 2 | The run did not start: an option is wrong or missing, a file is missing, or the tester is not installed |

## Cases

The script has no default list of cases, because the correct cases depend on the configuration of the cluster. SAPHanaSR-angi has two configuration variants, and the tester has cases for each one:

- Conservative: the cluster does not fence a node when HANA fails on it. Refer to the man page `SAPHanaSR-tests-angi-ScaleUp(7)`. Example: `nop,kill_secn_inst,kill_prim_inst`.
- Progressive: the cluster fences a node when HANA fails on it. The cases have the suffix `_fencing`. Refer to the man page `SAPHanaSR-tests-angi-ScaleUp_on-fail-fence(7)`. Example: `nop,kill_prim_inst_fencing`.

Cases that restart or fence a node, for example `kill_prim_node`, need a cluster that starts the node again and a node address that stays the same.
