# Copyright (C) 2026 Geon Technologies, LLC
#
# This file is part of vrtgen.
#
# vrtgen is free software: you can redistribute it and/or modify it under the
# terms of the GNU Lesser General Public License as published by the Free
# Software Foundation, either version 3 of the License, or (at your option)
# any later version.
#
# vrtgen is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE.  See the GNU Lesser General Public License for
# more details.
#
# You should have received a copy of the GNU Lesser General Public License
# along with this program.  If not, see http://www.gnu.org/licenses/.

"""
DIFI 1.3 payload YAML mappings.

These constructors used to walk the mapping keys purely to reject unknown ones and then discard
every value, so ``link_termination: true`` was validated and dropped. They now apply what they
validate, reject values a backend cannot act on, and range-check integers.
"""

import pytest
from helpers.utils import parse_document
from vrtgen.parser.model.command import _assign_scalar
from vrtgen.parser.model.types import IntegerType


def subfields(payload):
    return {f.name: f for f in payload.fields}


class TestErrorCodePayload:
    def test_flags_are_applied(self):
        _, payload = parse_document("""
        ecp: !ErrorCodePayload
          link_termination: true
          selected_tsm_not_allowed: true
        """)
        by_name = subfields(payload)
        assert by_name['link_termination'].value is True
        assert by_name['selected_tsm_not_allowed'].value is True
        assert by_name['buffer_overflow'].value is False

    def test_unknown_flag_rejected(self):
        with pytest.raises(ValueError, match='invalid error_code_payload field'):
            parse_document('ecp: !ErrorCodePayload\n  no_such_flag: true\n')

    def test_non_boolean_rejected_not_coerced(self):
        # A flag that silently stays False is the bug class this validation exists to remove.
        with pytest.raises(ValueError, match='must be a boolean'):
            parse_document('ecp: !ErrorCodePayload\n  link_termination: 1\n')

    def test_typo_in_nested_mapping_rejected(self):
        # IntegerType.parse_mapping ignores anything that is not bits/value, so the keys are
        # screened before delegating rather than trusted to the subfield.
        with pytest.raises(ValueError, match=r'invalid option\(s\) for'):
            parse_document('ecp: !ErrorCodePayload\n  link_termination:\n    valu: true\n')

    def test_scalar_node_constructs(self):
        _, payload = parse_document('ecp: !ErrorCodePayload')
        assert payload.enabled


class TestCountedList:
    """CountedList already applied its own options; these pin that so it is not re-reported."""

    def test_options_are_applied(self):
        _, counted = parse_document("""
        cl: !CountedList
          max_entries: 3
          entry_bits: 16
          count_pos: hi16
        """)
        assert counted.max_entries == 3
        assert counted.entry_bits == 16
        assert counted.count_pos == 'hi16'

    def test_count_bits_tracks_bits(self):
        _, counted = parse_document('cl: !CountedList\n  count_bits: 15\n  count_pos: lo15_flag\n')
        assert counted.bits == 15

    def test_typo_rejected(self):
        with pytest.raises(ValueError, match='invalid counted_list option'):
            parse_document('cl: !CountedList\n  max_entires: 3\n')


class TestSinkCapabilities:
    """
    The generated Table 4-26 payload is getters only and the Controllee only parses a received 0x8,
    so a scalar value has nowhere to go and is refused rather than retained-and-dropped. Nested
    list mappings DO reach a backend -- the VHDL capability clamp is sized from max_entries.
    """

    def test_scalar_value_refused(self):
        with pytest.raises(ValueError, match='no backend emits its value'):
            parse_document('sc: !SinkCapabilities\n  buffer_size: 4096\n')

    def test_unknown_key_reports_as_unknown(self):
        # The existence check runs first, so a typo does not get the misleading "unconsumed" text.
        with pytest.raises(ValueError, match='invalid sink_capabilities field'):
            parse_document('sc: !SinkCapabilities\n  not_a_field: 1\n')

    def test_nested_list_knob_is_applied(self):
        _, payload = parse_document("""
        sc: !SinkCapabilities
          supported_information_classes:
            max_entries: 4
        """)
        by_name = subfields(payload)
        assert by_name['supported_information_classes'].max_entries == 4
        assert by_name['supported_reference_points'].max_entries == 16

    def test_typo_in_nested_list_rejected(self):
        with pytest.raises(ValueError, match='invalid counted_list option'):
            parse_document(
                'sc: !SinkCapabilities\n  supported_information_classes:\n    max_entires: 4\n')

    def test_scalar_node_constructs(self):
        _, payload = parse_document('sc: !SinkCapabilities')
        assert payload.enabled


class TestSinkCapabilitiesQuery:
    """As for SinkCapabilities, with no CountedList subfields -- so every key is a refused scalar."""

    def test_scalar_value_refused(self):
        with pytest.raises(ValueError, match='no backend emits its value'):
            parse_document('sq: !SinkCapabilitiesQuery\n  short_sink_time_cal_int: 7\n')

    def test_unknown_key_rejected(self):
        with pytest.raises(ValueError, match='invalid sink_capabilities_query field'):
            parse_document('sq: !SinkCapabilitiesQuery\n  nope: 1\n')

    def test_scalar_node_constructs(self):
        _, payload = parse_document('sq: !SinkCapabilitiesQuery')
        assert payload.enabled


class TestAssignScalar:
    """
    IntegerType.range was defined and never used, so an out-of-range YAML value was silently
    truncated by the backend's literal formatting. No struct reachable with consumed=True has an
    integer subfield yet -- ErrorCodePayload is all booleans -- so exercise the helper directly.
    """

    @staticmethod
    def probe(bits=32):
        return IntegerType('probe', bits=bits, enabled=True, required=True)

    def test_in_range_assigned(self):
        field = self.probe()
        _assign_scalar(field, 4096, 'probe')
        assert field.value == 4096

    def test_top_of_range_accepted(self):
        field = self.probe()
        _assign_scalar(field, 0xFFFFFFFF, 'probe')
        assert field.value == 0xFFFFFFFF

    @pytest.mark.parametrize('value', [0x100000000, -1])
    def test_out_of_range_rejected(self, value):
        with pytest.raises(ValueError, match='outside the 32-bit range'):
            _assign_scalar(self.probe(), value, 'probe')

    @pytest.mark.parametrize('value', [True, '7'])
    def test_non_integer_rejected(self, value):
        # bool subclasses int, so it is excluded explicitly rather than becoming 1.
        with pytest.raises(ValueError, match='must be an integer'):
            _assign_scalar(self.probe(), value, 'probe')
