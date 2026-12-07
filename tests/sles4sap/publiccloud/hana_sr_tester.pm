# Copyright SUSE LLC
# SPDX-License-Identifier: FSFAP
# Summary: Run SAPHanaSR-tester cases against the HANA cluster.
# Maintainer: QE-SAP <qe-sap@suse.de>

=head1 NAME

sles4sap/publiccloud/hana_sr_tester.pm - Runs SAPHanaSR-tester cases against the HANA cluster.

=head1 DESCRIPTION

This module runs the playbook 'saphanasr-tester-prepare.yaml' of the
qe-sap-deployment project as the Ansible sequence 'test'. The playbook prepares
the cluster and installs SAPHanaSR-tester on the jumphost. Then the module gets
the script 'data/sles4sap/saphanasr_tester/saphanasr_tester_run.py' of this
repository, installs it on the jumphost as 'saphanasr-tester-run' and runs the
tester cases with it. The cluster must use SAPHanaSR-angi.

The module uploads the log and the result of each case and shows each case as one
test result. The module fails if a case fails.

Do not schedule this module together with 'sles4sap/publiccloud/hana_sr_takeover'
or 'sles4sap/publiccloud/hana_sr_test_secondary'. The playbook enables the
automated registration in the cluster. Those test modules register the old
primary manually.

This module is scheduled by C<hana_sr_schedule_tester.pm>.

=head1 SETTINGS

=over

=item B<HANASR_TESTER_CASES>

Mandatory. A comma-separated list of SAPHanaSR-tester cases, for example
'nop,kill_prim_inst'. The cases run in this sequence. The cases after a failed
case do not run, unless B<HANASR_TESTER_CONTINUE_ON_FAIL> is set.

=item B<HANASR_TESTER_CONTINUE_ON_FAIL>

Optional. Set it to '1' to run the remaining cases after a failed case. The
default is to stop at the first failed case. In both modes, the module fails if
a case fails.

=item B<HANASR_TESTER_INSTALL_METHOD>

Optional. How to install SAPHanaSR-tester on the jumphost: 'package', 'source'
or 'none'. The default is the method of the playbook.

=item B<HANASR_TESTER_VARIANT>

Optional. The SAPHanaSR-angi configuration variant that the playbook sets in the
cluster: 'conservative' or 'progressive'. The default is the variant of the
playbook. With 'progressive', the cluster fences a node when HANA fails on it:
set B<HANASR_TESTER_CASES> to cases of this variant, for example
'nop,kill_prim_inst_fencing'. Not supported on EC2.

=back

=head1 MAINTAINER

QE-SAP <qe-sap@suse.de>

=cut

use Mojo::Base 'sles4sap::publiccloud_basetest';
use testapi;
use sles4sap::qesap::qesapdeployment;
use serial_terminal 'select_serial_terminal';

sub test_flags {
    return {fatal => 1};
}

sub run {
    my ($self, $run_args) = @_;

    # Needed to have peering and ansible state propagated in post_fail_hook
    $self->import_context($run_args);

    select_serial_terminal;

    my $cases = get_required_var('HANASR_TESTER_CASES');
    my $results_dir = '/tmp/saphanasr-tester-results';
    my @prepare = ('saphanasr-tester-prepare.yaml', "-e tester_results_dir=$results_dir");
    push @prepare, '-e tester_install_method=' . get_var('HANASR_TESTER_INSTALL_METHOD')
      if get_var('HANASR_TESTER_INSTALL_METHOD');
    push @prepare, '-e tester_variant=' . get_var('HANASR_TESTER_VARIANT')
      if get_var('HANASR_TESTER_VARIANT');
    qesap_ansible_create_section(
        ansible_section => 'test',
        section_content => [join(' ', @prepare)]);

    my @ret = qesap_execute(
        cmd => 'ansible',
        cmd_options => '-s test',
        logname => 'qesap_exec_ansible_tester.log.txt',
        timeout => 1800,
        verbose => 1);
    die "The preparation for SAPHanaSR-tester failed. qesap.py returned $ret[0]" if $ret[0];

    my $script = '/usr/local/bin/saphanasr-tester-run';
    assert_script_run(join(' ', 'curl', '-v', '-fL',
            data_url('sles4sap/saphanasr_tester/saphanasr_tester_run.py'),
            '-o', $script));
    assert_script_run("chmod +x $script");

    # The script stops each case that runs too long. The command 'timeout' is
    # only a limit for the complete run: it stops the script, and the script
    # then stops the tester and writes the report.
    my $timeout = 4 * 3600;
    my $cmd = "$script --config $results_dir/runner.json --cases '$cases'";
    $cmd .= ' --continue-on-fail' if get_var('HANASR_TESTER_CONTINUE_ON_FAIL');
    my $rc = script_run("timeout -k 30 $timeout $cmd", timeout => $timeout + 60);

    foreach my $file (split(/\n/, script_output("ls -1 $results_dir/* 2>/dev/null", proceed_on_failure => 1))) {
        ($file =~ /\.xml$/) ? parse_extra_log('XUnit', $file) : upload_logs($file, failok => 1);
    }
    die "SAPHanaSR-tester failed. saphanasr-tester-run returned $rc" if $rc;
}

1;
