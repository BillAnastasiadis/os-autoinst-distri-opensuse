# SUSE's openQA tests
#
# Copyright 2026 SUSE LLC
# SPDX-License-Identifier: FSFAP

# Summary: Run SAPHanaSR-tester on a HanaSR-ScaleUp Performance Optimized cluster
#          configured in neighboring nodes (qemu/tap)
# Maintainer: qe-sap@suse.com

from testapi import *
from lockapi import barrier_wait
from mmapi import wait_for_children
from packaging.version import parse

perl.require("serial_terminal")
perl.require("utils")
perl.require("hacluster")
perl.require("sles4sap")

RESULTS_DIR = "/root/test"
SCRIPT = "/usr/local/bin/saphanasr-tester-run"

def is_supportserver():
    return get_var("SUPPORT_SERVER", 0)

def prepare_hanasr_tester(nodes):
    """
    FUNCTION: prepare_hanasr_tester
    DESCRIPTION: gets system ready to run SAPHanaSR-tester. It does so by configuring password-less SSH to the
                 cluster nodes, installing SAPHanaSR-tester and its dependencies
    """

    # Generate SSH private key
    assert_script_run("ssh-keygen -q -t ed25519 -N '' -f ~/.ssh/id_ed25519")

    # Add 'openqa.test' search domain to DNS configuration
    domain = "openqa.test"
    assert_script_run(f"sed -i -e 's/NETCONFIG_DNS_STATIC_SEARCHLIST=.*/NETCONFIG_DNS_STATIC_SEARCHLIST={domain}/' /etc/sysconfig/network/config")
    assert_script_run("netconfig update -f")

    # Add to known hosts
    for host in nodes:
        perl.hacluster.add_to_known_hosts(host)
        perl.hacluster.add_to_known_hosts(f"{host}.{domain}")
        perl.utils.exec_and_insert_password(f"ssh-copy-id -f root@{host}");

    # Install dependencies
    perl.utils.zypper_call("in python3-paramiko")
    paramiko_ver = script_output("rpm -q --qf 'ver=%{VERSION}\\n' python3-paramiko").split("=")[1]
    if (parse(paramiko_ver) < parse("3.4")):
        exit("SAPHanaSR-tester requires python3-paramiko >= 3.4")

    # Install SAPHanaSR-tester
    perl.utils.zypper_call("ar http://download.suse.de/ibs/home:/fmherschel/openSUSE_Tumbleweed/ SAPHanaSR_Tester")
    perl.utils.zypper_call("refresh")
    perl.utils.zypper_call("in SAPHanaSR-tester")

    # Ugly hack for current stable version of SAPHanaSR-tester: the tester version available as a package
    # in download.suse.de, reports a syntax error in a string replacement using " " as the line in question
    # has other double-quotes. Need to check whether the upstream version has this and perhaps open a bug
    assert_script_run(r"""sed -i "/cmd_pick =/s/\" \"/' '/" /usr/lib/SAPHanaSR-tester/saphana_sr_test.py""")

def prepare_test_script():
    # Copy the properties file included in the tester package. Focusing only in angi at the moment, but
    # perhaps "angi" below can be a variable
    assert_script_run("cp -i /usr/share/SAPHanaSR-tester/json/angi-ScaleUp/properties.json /root/")
    # Replace SID, Instance Number and Cluster Resource names in the properties file. Currently the support
    # server job does not have any of those values in settings. We would need to add them and avoid the
    # hardcoded values below
    sid = "HA1"
    instance_number = "00"
    topology = "cln_SAPHanaTpg"
    controller = "cln_SAPHanaCtl"
    assert_script_run(f"sed -i -e 's/HA1/{sid}/' -e 's/00/{instance_number}/' -e 's/cln_SAPHanaTop/{topology}/' -e 's/mst_SAPHanaCon/{controller}/' /root/properties.json")
    assert_script_run("cat /root/properties.json")
    # Prepare test directory
    assert_script_run(f"mkdir {RESULTS_DIR}")
    # Get the script that runs the tester cases from the data directory
    script_url = data_url("sles4sap/saphanasr_tester/saphanasr_tester_run.py")
    assert_script_run(f"curl -v -fL {script_url} -o {SCRIPT}")
    assert_script_run(f"chmod +x {SCRIPT}")

def run_tests(nodes):
    cases = get_required_var("HANASR_TESTER_CASES")
    # The script stops each case that runs too long. The command 'timeout' is only a limit for
    # the complete run: it stops the script, and the script then stops the tester and writes
    # the report
    timeout = 4 * 3600
    cmd = f"{SCRIPT} --nodes {' '.join(nodes)} --properties /root/properties.json --results-dir {RESULTS_DIR} --cases '{cases}'"
    if check_var("HANASR_TESTER_CONTINUE_ON_FAIL", "1"):
        cmd += " --continue-on-fail"
    return int(script_run(f"timeout -k 30 {timeout} {cmd}", timeout + 60))

def results():
    assert_script_run(f"tar -zcf /root/tester-results.tar.gz -C {RESULTS_DIR} .")
    upload_logs("/root/tester-results.tar.gz")
    # Each case is one test result. The report is missing when the script did not start
    junit = f"{RESULTS_DIR}/junit-saphanasr-tester.xml"
    if int(script_run(f"test -f {junit}")) == 0:
        parse_extra_log("XUnit", junit)

def _set_grub_timeout(time):
    try:
        int(time)
    except ValueError:
        exit("Grub timeout must be an integer")
    assert_script_run(f"sed -i -e 's/^GRUB_TIMEOUT=.*/GRUB_TIMEOUT={time}/' /etc/default/grub")
    assert_script_run(r"grub2-mkconfig -o /boot/grub2/grub.cfg") 

def enable_grub_timeout():
    _set_grub_timeout("10")

def disable_grub_timeout():
    _set_grub_timeout("-1")

def run(self):
    """
    NAME: sles4sap/sap_hanasr_tester.py

    MAINTAINER: QE-SAP <qe-sap@suse.de>

    DESCRIPTION: Run SAPHanaSR-tester on a HanaSR-ScaleUp Performance Optimized cluster
                 configured in neighboring nodes (qemu/tap). As SAPHanaSR-tester is expected
                 to run from a system outside the cluster nodes, this module attempt to
                 configure and run the test from the support server which should be otherwise
                 idle by the time the HANA node jobs are done configuring HanaSR.
                 The script data/sles4sap/saphanasr_tester/saphanasr_tester_run.py runs the
                 cases. Each case is one test result. The module fails in the support server
                 job if a case fails.

    OPENQA SETTINGS:

    * SUPPORT_SERVER: tells if a job is a support server or not
    * HANASR_TESTER_CASES: mandatory in the support server job. A comma-separated list of
      SAPHanaSR-tester cases, for example 'nop,kill_prim_inst'. The cases run in this sequence
    * HANASR_TESTER_CONTINUE_ON_FAIL: optional. Set it to '1' to run the remaining cases
      after a failed case. The default is to stop at the first failed case

    """
    perl.serial_terminal.select_serial_terminal()

    # For the moment, test is limited to HanaSR-ScaleUp Performance Optimized scenario
    # which consist of only 2 nodes and the support server

    # Record cluster status in the cluster jobs
    if not is_supportserver():
        # Some of the tests restart cluster nodes. We need to ensure they boot automatically
        # otherwise they get stuck in grub screen and fail later tests
        enable_grub_timeout()
        # Show state of the cluster before the tests
        perl.hacluster.save_state()
        perl.sles4sap.check_hanasr_attr(self)

    barrier_wait("HANASR_TESTER_STARTING")

    # Run SAPHanaSR-test from the support server
    rc = 0
    if is_supportserver():
        # Get cluster nodes' hostname's prefix
        prefix = get_var("CLUSTER_INFOS").split(":")[0]
        nodes = [f"{prefix}-node0{i}" for i in ["1", "2"]]

        prepare_hanasr_tester(nodes)
        prepare_test_script()
        rc = run_tests(nodes)
        results()

    barrier_wait("HANASR_TESTER_DONE")

    if not is_supportserver():
        # Upload the cluster report and the HANA traces of the node. They show what the cluster
        # and the HANA hooks did during the cases. Some cases restart the node, and then the
        # consoles are not logged in: reset them, so that the export logs in again
        reset_consoles()
        perl.hacluster.ha_export_logs()

    if rc:
        # openQA stops the parallel jobs of a job that fails: let the node jobs end first
        wait_for_children()
        exit(f"SAPHanaSR-tester failed. saphanasr-tester-run returned {rc}")

def test_flags(self):
    return {'fatal': 1, 'milestone': 1}

