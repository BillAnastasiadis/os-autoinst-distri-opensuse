# Copyright SUSE LLC
# SPDX-License-Identifier: FSFAP
# Summary: Run SAPHanaSR-tester cases against the HANA cluster.
# Maintainer: QE-SAP <qe-sap@suse.de>

=head1 NAME

sles4sap/publiccloud/hana_sr_tester.pm - Runs SAPHanaSR-tester cases against the HANA cluster.

=head1 DESCRIPTION

This module runs the SAPHanaSR-tester playbooks of the qe-sap-deployment project
as the Ansible sequence 'test'. The playbooks install SAPHanaSR-tester on the
jumphost, prepare the cluster and run the tester cases. The cluster must use
SAPHanaSR-angi.

The module uploads the log and the result of each case and shows each case as one
test result. The module fails if a case fails.

Do not schedule this module together with 'sles4sap/publiccloud/hana_sr_takeover'
or 'sles4sap/publiccloud/hana_sr_test_secondary'. The playbooks enable the
automated registration in the cluster. Those test modules register the old
primary manually.

This module is scheduled by C<hana_sr_schedule_tester.pm>.

=head1 SETTINGS

=over

=item B<HANASR_TESTER_CASES>

An optional, comma-separated list of SAPHanaSR-tester cases, for example
'nop,kill_prim_inst'. The default is the list of the playbook.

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

    my $results_dir = '/tmp/saphanasr-tester-results';
    my @prepare = ('saphanasr-tester-prepare.yaml', "-e tester_results_dir=$results_dir");
    push @prepare, '-e tester_install_method=' . get_var('HANASR_TESTER_INSTALL_METHOD')
      if get_var('HANASR_TESTER_INSTALL_METHOD');
    push @prepare, '-e tester_variant=' . get_var('HANASR_TESTER_VARIANT')
      if get_var('HANASR_TESTER_VARIANT');
    my @run = ('saphanasr-tester-run.yaml', "-e tester_results_dir=$results_dir");
    push @run, '-e tester_cases=' . get_var('HANASR_TESTER_CASES')
      if get_var('HANASR_TESTER_CASES');
    qesap_ansible_create_section(
        ansible_section => 'test',
        section_content => [join(' ', @prepare), join(' ', @run)]);

    # The run playbook stops each case that runs too long.
    # This timeout is only a limit for the complete sequence.
    my @ret = qesap_execute(
        cmd => 'ansible',
        cmd_options => '-s test',
        logname => 'qesap_exec_ansible_tester.log.txt',
        timeout => 4 * 3600,
        verbose => 1);

    foreach my $file (split(/\n/, script_output("ls -1 $results_dir/* 2>/dev/null", proceed_on_failure => 1))) {
        ($file =~ /\.xml$/) ? parse_extra_log('XUnit', $file) : upload_logs($file, failok => 1);
    }
    die "SAPHanaSR-tester failed. qesap.py returned $ret[0]" if $ret[0];
}

1;
