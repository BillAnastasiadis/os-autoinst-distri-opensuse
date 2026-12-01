# Copyright SUSE LLC
# SPDX-License-Identifier: FSFAP
# Summary: Test module for scheduling the SAPHanaSR-tester test.
# Maintainer: QE-SAP <qe-sap@suse.de>

=head1 NAME

sles4sap/publiccloud/hana_sr_schedule_tester.pm - Schedules the SAPHanaSR-tester test module.

=head1 DESCRIPTION

This module schedules the 'sles4sap/publiccloud/hana_sr_tester' test module.
The deployment test modules are scheduled with 'loadtest'. Thus this test module
must be scheduled with 'loadtest' too, to run after them.

=head1 SETTINGS

This module does not use settings. It passes the test run arguments to the scheduled test module.

=head1 MAINTAINER

QE-SAP <qe-sap@suse.de>

=cut

package hana_sr_schedule_tester;

use Mojo::Base 'sles4sap::publiccloud_basetest';
use testapi;
use main_common 'loadtest';

sub test_flags {
    return {fatal => 1};
}

sub run {
    my ($self, $run_args) = @_;

    # Needed to have peering and ansible state propagated in post_fail_hook
    $self->import_context($run_args);

    loadtest('sles4sap/publiccloud/hana_sr_tester', name => 'SAPHanaSR_tester', run_args => $run_args, @_);
}

1;
