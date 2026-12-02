# SUSE's openQA tests
#
# Copyright 2026 SUSE LLC
# SPDX-License-Identifier: FSFAP

# Summary: Run SAPHanaSR-tester on a HanaSR-ScaleUp Performance Optimized cluster
#          configured in neighboring nodes (qemu/tap)
# Maintainer: qe-sap@suse.com

from testapi import *
from lockapi import barrier_wait
from packaging.version import parse

perl.require("serial_terminal")
perl.require("utils")
perl.require("hacluster")
perl.require("sles4sap")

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

def prepare_test_script(node1, node2):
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
    assert_script_run("mkdir /root/test")
    test_script = f"""#!/bin/bash
# runtests 2024-09-18
NODE1="{node1}"; NODE2="{node2}"
ASTROOT=/usr/share/SAPHanaSR-tester/json/angi-ScaleUp
SECNCAS="standby_secn_node kill_secn_indexserver kill_secn_inst kill_secn_node kill_secn_pacemakerd"
PRIMCAS="block_sr standby_prim_node kill_prim_indexserver kill_prim_inst kill_prim_node free_log_area"
BOTHCAS="block_manual_takeover maintenance_cluster_turn_hana maintenance_with_standby_nodes maintenance_cluster_hana_running split_brain_prio nop"
TCASES="flup $SECNCAS free_log_area $PRIMCAS $BOTHCAS free_log_area"
for TEST in $TCASES; do
	echo "#### run test: $TEST ####"
	SAPHanaSR-testCluster --testFile $ASTROOT/$TEST.json --remoteNodes $NODE1 $NODE2 --defaultsFile $ASTROOT/defaults.json --logFile $TEST.log --properties ../properties.json --dumpFailures \
		--jsonOut $TEST.json
	sleep 10
	echo "#### end test: $TEST ####"
done
"""
    perl.utils.write_sut_file("/root/test/runtests", test_script)
    assert_script_run("chmod +x /root/test/runtests")
    assert_script_run("cat /root/test/runtests")

def run_tests():
    assert_script_run("cd /root/test")
    assert_script_run("./runtests 2>&1 | tee SAPHanaSR-tester.log", 3600)
    assert_script_run("cd")

def results():
    assert_script_run("cd /root/test")
    assert_script_run("tar -zcf /root/tester-results.tar.gz .")
    upload_logs("/root/tester-results.tar.gz")
    assert_script_run(r"""echo -n '{"tests": [' > results""")
    assert_script_run(r"NUMTESTS=$(ls *.json|wc -l)")
    assert_script_run(r"PASSED=$(egrep status.*pass *.json|cut -d: -f1|sort -u|wc -l)")
    assert_script_run(r"""for f in *.json; do TNAME=$(basename "$f" ".json"); RESULT=$(grep status "$f"|tail -1|cut -d\" -f4); echo -n '{"name": "' >> results; echo -n $TNAME >> results; echo -n '", "test_index": 0, "outcome": "' >> results; echo -n $RESULT >> results; echo -n '"}, ' >> results; done""")
    assert_script_run(r"sed -i -e '$ s/..$//' results")
    version = get_required_var("VERSION")
    assert_script_run("""echo -n '], "info": {"timestamp": 1796141973.1908567, "distro": "%s", "results_file": "results"}, "summary": {"duration": 919.3952400684357, "passed": ' >> results""" % (version))
    assert_script_run(r"""echo -n $PASSED >> results; echo -n ', "num_tests": ' >> results; echo -n $NUMTESTS >> results; echo '}}' >> results""")
    parse_extra_log("IPA", "/root/test/results")
    assert_script_run("cd /root")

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

    OPENQA SETTINGS:

    * SUPPORT_SERVER: tells if a job is a support server or not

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
    if is_supportserver():
        # Get cluster nodes' hostname's prefix
        prefix = get_var("CLUSTER_INFOS").split(":")[0]
        nodes = [f"{prefix}-node0{i}" for i in ["1", "2"]]

        prepare_hanasr_tester(nodes)
        prepare_test_script(nodes[0], nodes[1])
        run_tests()
        results()

    barrier_wait("HANASR_TESTER_DONE")

def test_flags(self):
    return {'fatal': 1, 'milestone': 1}

