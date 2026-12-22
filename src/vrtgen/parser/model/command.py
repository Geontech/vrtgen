from dataclasses import dataclass, field

from vrtgen.parser.model.types import *
from vrtgen.parser.model.base import Header, Packet, CIF
from vrtgen.parser.model.prologue import ClassIdentifier, Timestamp
from vrtgen.parser.model.cif0 import CIF0
from vrtgen.parser.model.cif1 import CIF1
from vrtgen.parser.model.cif2 import CIF2
from vrtgen.parser.model.cif7 import CIF7
from vrtgen.parser.value import parse_enable, parse_identifier_format, parse_action_mode, parse_timing_control

def _parse_nested(subfield, mapping, where):
    """
    Apply a nested YAML mapping to ``subfield``.

    ``CountedList.parse_mapping`` validates its own option names, but the generic
    ``IntegerType.parse_mapping`` ignores anything that is not ``bits``/``value``, so a typo there
    would be accepted and dropped. Screen the keys here rather than trust the subfield.
    """
    if not isinstance(subfield, CountedList):
        unknown = set(mapping) - {'bits', 'value'}
        if unknown:
            raise ValueError(
                'invalid option(s) for {}: {}'.format(where, ', '.join(sorted(unknown))))
    subfield.parse_mapping(**mapping)

def _assign_scalar(subfield, val, where):
    """
    Assign a scalar, range-checking integers against the subfield's declared width.

    ``IntegerType.range`` already derives the bounds and nothing used them, so an out-of-range YAML
    value was silently truncated by the backend's literal formatting instead of being rejected.
    """
    if getattr(subfield, 'is_integer', False):
        # bool subclasses int, so exclude it explicitly rather than let ``true`` become 1.
        if isinstance(val, bool) or not isinstance(val, int):
            raise ValueError('{} must be an integer, got {!r}'.format(where, val))
        minval, maxval = subfield.range
        if not minval <= val <= maxval:
            raise ValueError('{} value {} is outside the {}-bit range [{}, {}]'.format(
                where, val, subfield.bits, minval, maxval))
    subfield.value = val

def _assign_subfields(struct, mapping, label, consumed=True):
    """
    Validate a YAML mapping against ``struct``'s subfields and ASSIGN the values.

    The DIFI 1.3 payload constructors used to walk the mapping keys purely to reject unknown ones
    and then discard every value, so ``link_termination: true`` was checked for existence and
    dropped. This does both halves.

    ``consumed=False`` marks a payload whose SCALAR values no backend emits: the key is still
    checked for existence and then refused, so a knob that cannot reach the output fails loudly
    instead of looking configured. It does not apply to a nested mapping, which configures the
    subfield itself -- a CountedList's ``max_entries``/``count_bits``/``count_pos`` drive the VHDL
    backend's capability clamp logic, so those must keep working. Flip it to True in step with
    whatever starts emitting the scalar values.
    """
    by_name = {f.name: f for f in struct.fields}
    for key, val in mapping.items():
        if key not in by_name:
            raise ValueError('invalid {} field provided: {}'.format(label, key))
        subfield = by_name[key]
        where = '{} field {}'.format(label, key)
        if isinstance(val, dict):
            _parse_nested(subfield, val, where)
        elif not consumed:
            raise ValueError(
                "{0} field '{1}' is understood by the parser but no backend emits its value: the "
                "generated DIFI 1.3 capability payload is read-only, so setting {1} would have "
                "no effect on the output".format(label, key))
        elif getattr(subfield, 'is_boolean', False):
            # Reject 0/1 and "true" rather than coercing: a flag that silently stays False is the
            # class of bug this helper exists to remove.
            if not isinstance(val, bool):
                raise ValueError('{} must be a boolean, got {!r}'.format(where, val))
            subfield.value = val
        else:
            _assign_scalar(subfield, val, where)

@dataclass
class CommandHeader(Header):
    """
    VRT Packet Header with Command Packet-Specific Indicator Bits (5.1.1.1)
    """
    acknowledge_packet : BooleanType = field(default_factory=lambda: BooleanType('acknowledge_packet', enabled=True, required=True, packed_tag=PackedTag(26,1,0,0)))
    cancellation_packet : BooleanType = field(default_factory=lambda: BooleanType('cancellation_packet', enabled=True, required=True, packed_tag=PackedTag(24,1,0,0)))
    
    def __post_init__(self):
        super().__post_init__()
        self.type_ = type(self).__name__
        self.packet_type.value = PacketType.COMMAND

@dataclass
class ExtensionCommandHeader(CommandHeader):
    """
    VRT Packet Header with Extension Command Packet-Specific Indicator Bits (5.1.1.1)
    """
    def __post_init__(self):
        super().__post_init__()
        self.type_ = type(self).__name__
        self.packet_type.value = PacketType.EXTENSION_COMMAND

@dataclass
class ControlAcknowledgeMode(PackedStruct):
    """
    Control/Acknowledge Mode Field (8.2.1).
    """
    name : str = 'cam'
    controllee_enable : EnableIndicatorType = field(default_factory=lambda: EnableIndicatorType('controllee_enable', is_enable=True, packed_tag=PackedTag(31,1,0,0)))
    controllee_format : EnumType = field(default_factory=lambda: EnumType('controllee_format', type_=IdentifierFormat, packed_tag=PackedTag(30,1,0,0)))
    controller_enable : EnableIndicatorType = field(default_factory=lambda: EnableIndicatorType('controller_enable', is_enable=True, packed_tag=PackedTag(29,1,0,0)))
    controller_format : EnumType = field(default_factory=lambda: EnumType('controller_format', type_=IdentifierFormat, packed_tag=PackedTag(28,1,0,0)))
    permit_partial : BooleanType = field(default_factory=lambda: BooleanType('permit_partial', packed_tag=PackedTag(27,1,0,0)))
    permit_warnings : BooleanType = field(default_factory=lambda: BooleanType('permit_warnings', packed_tag=PackedTag(26,1,0,0)))
    permit_errors : BooleanType = field(default_factory=lambda: BooleanType('permit_errors', packed_tag=PackedTag(25,1,0,0)))
    action_mode : EnumType = field(default_factory=lambda: EnumType('action_mode', type_=ActionMode, packed_tag=PackedTag(24,2,0,0)))
    # nack_only : BooleanType = field(default_factory=lambda: BooleanType('nack_only', packed_tag=PackedTag(22,1,0,0)))
    timing_control : EnumType = field(default_factory=lambda: EnumType('timing_control', type_=TimestampControlMode, packed_tag=PackedTag(14,3,0,0)))
    packed_0 : PackedType = field(default_factory=lambda: PackedType('packed_0', bits=32, packed_tag=PackedTag(0,32,0)))

    def __post_init__(self):
        super().__post_init__()
        self.type_ = type(self).__name__
        self.bits = 32

    def _validate(self, mapping):
        for field in mapping:
            error_msg = 'invalid cam field provided: ' + field  
            if not field in [f.name for f in self.fields]:
                raise ValueError(error_msg)
            else:
                for cls_field in self.fields:
                    if cls_field.name == field and isinstance(cls_field, EnableIndicatorType) and cls_field.is_enable:
                        raise ValueError(error_msg)                

    def _parse_mapping(self, mapping):
        for key,val in mapping.items():
            if isinstance(self.__dict__[key], BooleanType):
                if isinstance(val, str):
                    mode = parse_enable(val)
                    self.__dict__[key].enabled = True if (mode == Mode.REQUIRED or mode == Mode.OPTIONAL) else False
                    self.__dict__[key].required = True if (mode == Mode.REQUIRED) else False
                    self.__dict__[key].value = (mode == Mode.REQUIRED)
                elif isinstance(val, bool):
                    self.__dict__[key].enabled = val
                    self.__dict__[key].required = val
                    self.__dict__[key].value = val
                else:
                    raise TypeError('invalid option {} for {}'.format(val,key))
            elif key == 'controllee_format' or key == 'controller_format':
                self.__dict__[key].value = parse_identifier_format(val)
                self.__dict__[key].enabled = True
                self.__dict__[key].required = True
            elif key == 'action_mode':
                if val == 'required' or val == 'optional':
                    mode = parse_enable(val)
                    self.__dict__[key].enabled = True if (mode == Mode.REQUIRED or mode == Mode.OPTIONAL) else False
                    self.__dict__[key].required = True if (mode == Mode.REQUIRED) else False
                    if mode == Mode.REQUIRED:
                        self.__dict__[key].value = True
                else:
                    self.__dict__[key].value = parse_action_mode(val)
                    self.__dict__[key].enabled = True
                    self.__dict__[key].required = True
                    # Check for valid combinations of action_mode and acknowledge requests
                    if self.action_mode.value == enums.ActionMode.NO_ACTION:
                        if not self.req_s.value:
                            raise ValueError('When action_mode set to none, req_s must be true')
                        elif self.req_x.value or self.req_v.value:
                            raise ValueError('When action_mode set to none, req_x and req_v must be false')
                        elif self.req_w.value or self.req_er.value:
                            raise ValueError('When action_mode set to none, req_w and req_er must be false')
                        
            # elif key == 'timing_control':
            #     self.__dict__[key].value = parse_timing_control(val)
            #     self.__dict__[key].enabled = True
            #     self.__dict__[key].required = True

    def validate_and_parse_mapping(self, **mapping):
        self._validate(mapping)
        self._parse_mapping(mapping)

@dataclass
class ControlCAM(ControlAcknowledgeMode):
    """
    Control Packet Control/Acknowledge Mode Field (8.3.1).
    """
    req_v : BooleanType = field(default_factory=lambda: BooleanType('req_v', packed_tag=PackedTag(20,1,0,0)))
    req_x : BooleanType = field(default_factory=lambda: BooleanType('req_x', packed_tag=PackedTag(19,1,0,0)))
    req_s : BooleanType = field(default_factory=lambda: BooleanType('req_s', packed_tag=PackedTag(18,1,0,0)))
    req_w : BooleanType = field(default_factory=lambda: BooleanType('req_w', packed_tag=PackedTag(17,1,0,0)))
    req_er : BooleanType = field(default_factory=lambda: BooleanType('req_er', packed_tag=PackedTag(16,1,0,0)))

    @property
    def is_control(self):
        return True

@dataclass
class AcknowledgeCAM(ControlAcknowledgeMode):
    """
    Acknowledge Packet Control/Acknowledge Mode Field (8.4.1).
    """
    ack_v : BooleanType = field(default_factory=lambda: BooleanType('ack_v', packed_tag=PackedTag(20,1,0,0)))
    ack_x : BooleanType = field(default_factory=lambda: BooleanType('ack_x', packed_tag=PackedTag(19,1,0,0)))
    ack_s : BooleanType = field(default_factory=lambda: BooleanType('ack_s', packed_tag=PackedTag(18,1,0,0)))
    ack_w : BooleanType = field(default_factory=lambda: BooleanType('ack_w', packed_tag=PackedTag(17,1,0,0)))
    ack_er : BooleanType = field(default_factory=lambda: BooleanType('ack_er', packed_tag=PackedTag(16,1,0,0)))
    partial_action : BooleanType = field(default_factory=lambda: BooleanType('partial_action', packed_tag=PackedTag(11,1,0,0)))
    scheduled_or_executed : BooleanType = field(default_factory=lambda: BooleanType('scheduled_or_executed', packed_tag=PackedTag(10,1,0,0)))

    @property
    def is_ack(self):
        return True

@dataclass
class ErrorCodePayload(PackedStruct):
    """
    DIFI 1.3 Status Report Control Error Code Payload, two 32-bit words [DIFI 1.3 sec. 4.4.5].

    Word 1 carries packet-error flags; word 2 carries sink-error flags and warnings. Exposed by the
    VHDL backend as a single 64-bit vector port ``error_code_payload`` (word 1 in the high 32 bits,
    word 2 in the low 32 bits); the named sub-fields below document the wire bit layout and the bit
    positions used by the link-establishment FSM.

    Bit positions match the normative standard ISTO 4900 / DIFI v1.3.0 (July 2025), Table 4-30 Error
    Code Fields. (Supersedes the earlier MILCOM-2024-deck layout, which placed Link Active Timeout at
    word2 bit 27 and omitted the low Word 1 / quantitative-flag bits.)
    """
    name : str = 'error_code_payload'
    # --- Word 1 (field_word 0): Packet Errors / Warnings ---
    selected_packet_type_not_defined                : BooleanType = field(default_factory=lambda: BooleanType('selected_packet_type_not_defined', packed_tag=PackedTag(31,1,0,0)))
    selected_tsm_not_allowed                        : BooleanType = field(default_factory=lambda: BooleanType('selected_tsm_not_allowed', packed_tag=PackedTag(30,1,0,0)))
    selected_tsi_not_allowed                        : BooleanType = field(default_factory=lambda: BooleanType('selected_tsi_not_allowed', packed_tag=PackedTag(29,1,0,0)))
    selected_tsf_not_allowed                        : BooleanType = field(default_factory=lambda: BooleanType('selected_tsf_not_allowed', packed_tag=PackedTag(28,1,0,0)))
    incorrectly_specified_packet_size               : BooleanType = field(default_factory=lambda: BooleanType('incorrectly_specified_packet_size', packed_tag=PackedTag(27,1,0,0)))
    specified_pad_bit_count_not_permitted           : BooleanType = field(default_factory=lambda: BooleanType('specified_pad_bit_count_not_permitted', packed_tag=PackedTag(26,1,0,0)))
    specified_information_class_not_defined          : BooleanType = field(default_factory=lambda: BooleanType('specified_information_class_not_defined', packed_tag=PackedTag(25,1,0,0)))
    specified_packet_class_not_in_information_class  : BooleanType = field(default_factory=lambda: BooleanType('specified_packet_class_not_in_information_class', packed_tag=PackedTag(24,1,0,0)))
    packet_class_not_defined                        : BooleanType = field(default_factory=lambda: BooleanType('packet_class_not_defined', packed_tag=PackedTag(23,1,0,0)))
    late_context_packet_arrival                     : BooleanType = field(default_factory=lambda: BooleanType('late_context_packet_arrival', packed_tag=PackedTag(22,1,0,0)))
    late_data_packet_arrival                        : BooleanType = field(default_factory=lambda: BooleanType('late_data_packet_arrival', packed_tag=PackedTag(21,1,0,0)))
    reference_point_not_recognized                  : BooleanType = field(default_factory=lambda: BooleanType('reference_point_not_recognized', packed_tag=PackedTag(20,1,0,0)))
    bandwidth_too_large_for_sample_rate             : BooleanType = field(default_factory=lambda: BooleanType('bandwidth_too_large_for_sample_rate', packed_tag=PackedTag(19,1,0,0)))
    fractional_hz_specified                         : BooleanType = field(default_factory=lambda: BooleanType('fractional_hz_specified', packed_tag=PackedTag(18,1,0,0)))
    if_ref_frequency_resolution_error               : BooleanType = field(default_factory=lambda: BooleanType('if_ref_frequency_resolution_error', packed_tag=PackedTag(17,1,0,0)))
    if_ref_frequency_out_of_range                   : BooleanType = field(default_factory=lambda: BooleanType('if_ref_frequency_out_of_range', packed_tag=PackedTag(16,1,0,0)))
    rf_ref_frequency_resolution_error               : BooleanType = field(default_factory=lambda: BooleanType('rf_ref_frequency_resolution_error', packed_tag=PackedTag(15,1,0,0)))
    rf_ref_frequency_out_of_range                   : BooleanType = field(default_factory=lambda: BooleanType('rf_ref_frequency_out_of_range', packed_tag=PackedTag(14,1,0,0)))
    if_offset_too_large                             : BooleanType = field(default_factory=lambda: BooleanType('if_offset_too_large', packed_tag=PackedTag(13,1,0,0)))
    reference_level_mismatch                        : BooleanType = field(default_factory=lambda: BooleanType('reference_level_mismatch', packed_tag=PackedTag(12,1,0,0)))
    sample_rate_resolution_error                    : BooleanType = field(default_factory=lambda: BooleanType('sample_rate_resolution_error', packed_tag=PackedTag(11,1,0,0)))
    sample_rate_out_of_range                        : BooleanType = field(default_factory=lambda: BooleanType('sample_rate_out_of_range', packed_tag=PackedTag(10,1,0,0)))
    data_payload_config_incorrectly_specified       : BooleanType = field(default_factory=lambda: BooleanType('data_payload_config_incorrectly_specified', packed_tag=PackedTag(9,1,0,0)))
    unsupported_bit_depth                           : BooleanType = field(default_factory=lambda: BooleanType('unsupported_bit_depth', packed_tag=PackedTag(8,1,0,0)))
    frequency_allocation_conflict                   : BooleanType = field(default_factory=lambda: BooleanType('frequency_allocation_conflict', packed_tag=PackedTag(7,1,0,0)))
    simultaneous_stream_capacity_exceeded           : BooleanType = field(default_factory=lambda: BooleanType('simultaneous_stream_capacity_exceeded', packed_tag=PackedTag(6,1,0,0)))
    sink_bandwidth_capacity_exceeded                : BooleanType = field(default_factory=lambda: BooleanType('sink_bandwidth_capacity_exceeded', packed_tag=PackedTag(5,1,0,0)))
    timeout_link_termination                        : BooleanType = field(default_factory=lambda: BooleanType('timeout_link_termination', packed_tag=PackedTag(4,1,0,0)))
    packed_0 : PackedType = field(default_factory=lambda: PackedType('packed_0', bits=32, packed_tag=PackedTag(0,32,0)))
    # --- Word 2 (field_word 1): Sink Errors / Warnings ---
    frequency_lol_data_stoppage                     : BooleanType = field(default_factory=lambda: BooleanType('frequency_lol_data_stoppage', packed_tag=PackedTag(31,1,1,0)))
    timebase_lol_data_stoppage                      : BooleanType = field(default_factory=lambda: BooleanType('timebase_lol_data_stoppage', packed_tag=PackedTag(30,1,1,0)))
    buffer_underflow                                : BooleanType = field(default_factory=lambda: BooleanType('buffer_underflow', packed_tag=PackedTag(29,1,1,0)))
    buffer_overflow                                 : BooleanType = field(default_factory=lambda: BooleanType('buffer_overflow', packed_tag=PackedTag(28,1,1,0)))
    beam_interference                               : BooleanType = field(default_factory=lambda: BooleanType('beam_interference', packed_tag=PackedTag(27,1,1,0)))
    context_error_timeout                           : BooleanType = field(default_factory=lambda: BooleanType('context_error_timeout', packed_tag=PackedTag(26,1,1,0)))
    link_termination                                : BooleanType = field(default_factory=lambda: BooleanType('link_termination', packed_tag=PackedTag(25,1,1,0)))
    # --- Word 2 Warnings ---
    probable_packet_drop_context                    : BooleanType = field(default_factory=lambda: BooleanType('probable_packet_drop_context', packed_tag=PackedTag(15,1,1,0)))
    probable_packet_drop_data                       : BooleanType = field(default_factory=lambda: BooleanType('probable_packet_drop_data', packed_tag=PackedTag(14,1,1,0)))
    nearly_late_context_packet_arrival              : BooleanType = field(default_factory=lambda: BooleanType('nearly_late_context_packet_arrival', packed_tag=PackedTag(13,1,1,0)))
    # Nearly Late Data Packet Arrival = Word 2 bit 12, per the Table 4-30 / Figure 4-30 bit-layout
    # graphic (contiguous warnings 15..12). The per-bit prose in sec 4.4.5 says "bit 11"; that is a
    # spec typo -- the authoritative bit-layout graphic governs, so bit 12 is correct.
    nearly_late_data_packet_arrival                 : BooleanType = field(default_factory=lambda: BooleanType('nearly_late_data_packet_arrival', packed_tag=PackedTag(12,1,1,0)))
    # --- Word 2 Quantitative Flags ---
    reference_level_limit                           : BooleanType = field(default_factory=lambda: BooleanType('reference_level_limit', packed_tag=PackedTag(4,1,1,0)))
    sample_rate_bandwidth_limits                    : BooleanType = field(default_factory=lambda: BooleanType('sample_rate_bandwidth_limits', packed_tag=PackedTag(3,1,1,0)))
    packed_1 : PackedType = field(default_factory=lambda: PackedType('packed_1', bits=32, packed_tag=PackedTag(0,32,1)))

    def __post_init__(self):
        super().__post_init__()
        self.type_ = type(self).__name__
        self.bits = 64

    def validate_and_parse_mapping(self, **mapping):
        # Retained, not yet emitted: the generated error_code_payload() setter makes a YAML default
        # usable, but nothing folds these flags into the constructor's 64-bit word yet.
        _assign_subfields(self, mapping, 'error_code_payload')

@dataclass
class CountedList(Field):
    """
    DIFI 1.3 variable-length capability list [ISTO 4900 / DIFI v1.3.0, Table 4-26]: a count followed
    by ``count`` entries of ``entry_bits`` each. The exact wire packing varies per list, controlled
    by ``count_pos``:

    * ``hi16``      - count in bits [31:16] of the first word, entry 0 shares bits [15:0] of that
                      same word; entries are 16-bit, two per 32-bit word (Supported Information
                      Classes).
    * ``lo16``      - count in bits [15:0] of its own word ([31:16] reserved); entries start in the
                      next word (Supported Reference Points, 32-bit, one per word).
    * ``lo15_flag`` - count in bits [14:0] of its own word, bit 15 = 1 discrete / 0 range,
                      [31:16] reserved; entries start in the next word (Sample Rates / IF & RF
                      Reference Frequencies / IF Band Offsets, 64-bit, two words per entry).

    ``paired_name`` (Sample Rates -> Max Bandwidths) marks a SECOND array governed by this single
    count: the wire carries ``count`` primary entries then ``count`` paired entries.

    The VHDL backend renders each list as ``<name>_count`` + ``<name>`` (bounded array) + a valid,
    plus ``<paired_name>`` when paired. Arrays are word-aligned: each entry occupies
    ``entry_words`` 32-bit slots (sub-32-bit entries right-justified in one slot).
    """
    name : str = 'counted_list'
    count_bits : int = 16
    entry_bits : int = 32
    max_entries : int = 16
    count_pos : str = 'lo16'          # 'hi16' | 'lo16' | 'lo15_flag'
    paired_name : str = ''            # second array sharing this count (e.g. supported_max_bandwidths)
    paired_entry_bits : int = 0
    # --- Range form (Table 4-27). A 'lo15_flag' section is discrete when its flag-word bit 15 = 1
    #     (the count+entries path above) and a RANGE when bit 15 = 0. range_kind selects the range
    #     layout used when bit 15 = 0; '' means this list has no range variant (always discrete). ---
    range_kind : str = ''             # '' none | 'counted' (N min/max/res triples) | 'fixed' (one min/max/res group)
    range_entry_bits : int = 0        # bits per range entry/group (e.g. 192 = min|max|res, 64 each)
    range_extra_bits : int = 0        # extra trailing range word(s) beyond the triples (Sample Rate: Min SR:BW ratio = 32)

    def __post_init__(self):
        self.type_ = type(self).__name__
        self.bits = self.count_bits

    @property
    def is_counted_list(self):
        return True

    @property
    def has_range(self):
        return self.range_kind in ('counted', 'fixed')

    @property
    def range_entry_words(self):
        return (self.range_entry_bits + 31) // 32 if self.range_kind else 0

    @property
    def range_extra_words(self):
        return (self.range_extra_bits + 31) // 32 if self.range_extra_bits else 0

    @property
    def range_array_bits(self):
        # Range payload buffer width (word-aligned). counted: N bounded min/max/res triples;
        # fixed: a single triple group; plus any extra trailing range word(s).
        if self.range_kind == 'counted':
            return (self.max_entries * self.range_entry_words + self.range_extra_words) * 32
        if self.range_kind == 'fixed':
            return (self.range_entry_words + self.range_extra_words) * 32
        return 0

    @property
    def entry_words(self):
        return (self.entry_bits + 31) // 32

    @property
    def entries_per_word(self):
        return (32 // self.entry_bits) if self.entry_bits < 32 else 1

    @property
    def count_shares_first_word(self):
        return self.count_pos == 'hi16'

    @property
    def has_flag_bit(self):
        return self.count_pos == 'lo15_flag'

    @property
    def array_bits(self):
        return self.max_entries * self.entry_words * 32

    @property
    def paired_entry_words(self):
        return (self.paired_entry_bits + 31) // 32 if self.paired_name else 0

    @property
    def paired_array_bits(self):
        return self.max_entries * self.paired_entry_words * 32 if self.paired_name else 0

    def parse_mapping(self, **mapping):
        for key, val in mapping.items():
            if key in ('count_bits', 'entry_bits', 'max_entries', 'paired_entry_bits',
                       'range_entry_bits', 'range_extra_bits'):
                self.__dict__[key] = int(val)
            elif key in ('count_pos', 'paired_name', 'range_kind'):
                self.__dict__[key] = str(val)
            else:
                raise ValueError('invalid counted_list option: ' + key)
        self.bits = self.count_bits

@dataclass
class SinkCapabilities(PackedStruct):
    """
    DIFI 1.3 Sink Capabilities Response Acknowledge payload, long form / discrete values
    [ISTO 4900 / DIFI v1.3.0, Table 4-26]. A sequence of variable-length capability lists (each with
    its own per-list count packing) followed by fixed link-parameter words. Disabled unless set in
    YAML via ``!SinkCapabilities``.

    Field order and packing follow Table 4-26 exactly. The range long form (Table 4-27) and short
    form (Table 4-28) are separate variants (not this struct).
    """
    name : str = 'sink_capabilities'
    # --- Leading indicator words (Table 4-26 words 12-13), emitted before the payload. CIF0 bit 31
    #     is the long(0)/short(1) form-select bit; CIF1 indicates the Buffer Size / long payload. ---
    cif0 : IntegerType = field(default_factory=lambda: IntegerType('cif0', bits=32, enabled=True, required=True))
    cif1 : IntegerType = field(default_factory=lambda: IntegerType('cif1', bits=32, enabled=True, required=True))
    # --- Variable-length capability lists (each list's count packing per Table 4-26) ---
    supported_information_classes : CountedList = field(default_factory=lambda: CountedList('supported_information_classes', count_bits=16, entry_bits=16, max_entries=16, count_pos='hi16', enabled=True, required=True))
    supported_reference_points    : CountedList = field(default_factory=lambda: CountedList('supported_reference_points', count_bits=16, entry_bits=32, max_entries=16, count_pos='lo16', enabled=True, required=True))
    # Sample Rates and Max Bandwidths share ONE count (word 22, bit15=discrete): N sample rates
    # (64-bit) then N max bandwidths (64-bit). Range form (bit15=0, Table 4-27): a fixed group
    # Min SR | Max SR | Resolution-or-Ratio (64 each) + Min SR:BW ratio (32); no paired bandwidths.
    supported_sample_rates        : CountedList = field(default_factory=lambda: CountedList('supported_sample_rates', count_bits=15, entry_bits=64, max_entries=16, count_pos='lo15_flag', paired_name='supported_max_bandwidths', paired_entry_bits=64, range_kind='fixed', range_entry_bits=192, range_extra_bits=32, enabled=True, required=True))
    # IF/RF Reference Frequencies: range form (bit15=0) is a counted list of N min|max|res triples (192-bit, 6 words each).
    supported_if_ref_frequencies  : CountedList = field(default_factory=lambda: CountedList('supported_if_ref_frequencies', count_bits=15, entry_bits=64, max_entries=16, count_pos='lo15_flag', range_kind='counted', range_entry_bits=192, enabled=True, required=True))
    supported_rf_ref_frequencies  : CountedList = field(default_factory=lambda: CountedList('supported_rf_ref_frequencies', count_bits=15, entry_bits=64, max_entries=16, count_pos='lo15_flag', range_kind='counted', range_entry_bits=192, enabled=True, required=True))
    # IF Band Offsets: range form (bit15=0) is a single fixed Min | Max | Resolution group (192-bit, 6 words); count forced 0.
    supported_if_band_offsets     : CountedList = field(default_factory=lambda: CountedList('supported_if_band_offsets', count_bits=15, entry_bits=64, max_entries=16, count_pos='lo15_flag', range_kind='fixed', range_entry_bits=192, enabled=True, required=True))
    # --- Fixed link-parameter words (Table 4-26 words 56-70) ---
    reference_level_caps          : IntegerType = field(default_factory=lambda: IntegerType('reference_level_caps', bits=64, enabled=True, required=True))   # min[63:48]|max[47:32] ; res[31:16]|rsvd[15:0]
    timestamp_adjustment          : IntegerType = field(default_factory=lambda: IntegerType('timestamp_adjustment', bits=64, enabled=True, required=True))   # optional (zeros if not provided)
    bit_depth_max_streams         : IntegerType = field(default_factory=lambda: IntegerType('bit_depth_max_streams', bits=32, enabled=True, required=True))  # bitdepth[31:19]|rsvd[18:16]|max_streams[15:0]
    buffer_size                   : IntegerType = field(default_factory=lambda: IntegerType('buffer_size', bits=64, enabled=True, required=True))
    nearly_late_time_threshold    : IntegerType = field(default_factory=lambda: IntegerType('nearly_late_time_threshold', bits=64, enabled=True, required=True))
    link_active_timeout_period    : IntegerType = field(default_factory=lambda: IntegerType('link_active_timeout_period', bits=96, enabled=True, required=True))    # 3 words (Table 4-26 w65-67)
    context_error_timeout_period  : IntegerType = field(default_factory=lambda: IntegerType('context_error_timeout_period', bits=96, enabled=True, required=True))  # 3 words (Table 4-26 w68-70)
    # --- Short-form payload (Table 4-28): control/reception timestamp echo, used when CIF0 bit 31 = 1
    #     (latency/heartbeat). CIF1 is NOT present in the short form; these replace the long payload. ---
    short_control_int_ts          : IntegerType = field(default_factory=lambda: IntegerType('short_control_int_ts', bits=32, enabled=True, required=True))    # echoed query integer ts
    short_control_frac_ts         : IntegerType = field(default_factory=lambda: IntegerType('short_control_frac_ts', bits=64, enabled=True, required=True))   # echoed query fractional ts
    short_reception_int_ts        : IntegerType = field(default_factory=lambda: IntegerType('short_reception_int_ts', bits=32, enabled=True, required=True))  # sink reception integer ts
    short_reception_frac_ts       : IntegerType = field(default_factory=lambda: IntegerType('short_reception_frac_ts', bits=64, enabled=True, required=True)) # sink reception fractional ts

    def __post_init__(self):
        super().__post_init__()
        self.type_ = type(self).__name__
        self._dynamic_size = True

    @property
    def leading_words(self):
        # Fixed indicator words emitted before the capability lists (CIF0, CIF1).
        return [f for f in self.fields if f.name in ('cif0', 'cif1')]

    @property
    def counted_lists(self):
        return [f for f in self.fields if getattr(f, 'is_counted_list', False)]

    @property
    def scalar_fields(self):
        # Trailing long-form link-parameter words (excludes CIF0/CIF1 leading + short-form fields).
        return [f for f in self.fields if f.enabled and not getattr(f, 'is_counted_list', False)
                and f.name not in ('cif0', 'cif1') and not f.name.startswith('short_')]

    @property
    def short_fields(self):
        # Short-form payload words (Table 4-28), used when CIF0 bit 31 = 1.
        return [f for f in self.fields if f.name.startswith('short_')]

    def validate_and_parse_mapping(self, **mapping):
        # The generated Table 4-26 payload is getters only -- no list or scalar setters, and the
        # Controllee only parses a received 0x8 -- so a scalar value has nowhere to go. Nested list
        # mappings still apply: the VHDL backend sizes its clamp logic from max_entries.
        _assign_subfields(self, mapping, 'sink_capabilities', consumed=False)

@dataclass
class SinkCapabilitiesQuery(PackedStruct):
    """
    DIFI 1.3 Sink Capabilities Query Control payload [ISTO 4900 / DIFI v1.3.0, Tables 4-24/4-25].
    Disabled unless set in YAML via ``!SinkCapabilitiesQuery``.

    Long form  (CIF0 bit 31 = 0, Table 4-24): CIF0 + CIF1 indicator words only -> 13-word packet.
    Short form (CIF0 bit 31 = 1, Table 4-25): CIF0 (no CIF1) + a 3-word Sink Time Calibration field
    (integer seconds = 1 word, fractional seconds = 2 words) -> 15-word packet.

    Reuses the same leading/short form-variant machinery as ``SinkCapabilities`` but has no
    capability lists or scalar link parameters, so the generator views below return empty lists.
    """
    name : str = 'sink_capabilities_query'
    # --- Leading indicator words (Table 4-24/4-25 word 12-13). CIF0 bit 31 = long(0)/short(1). ---
    cif0 : IntegerType = field(default_factory=lambda: IntegerType('cif0', bits=32, enabled=True, required=True))
    cif1 : IntegerType = field(default_factory=lambda: IntegerType('cif1', bits=32, enabled=True, required=True))
    # --- Short-form payload (Table 4-25 words 13-15): Sink Time Calibration, present only when CIF0
    #     bit 31 = 1. Conveys the Source->Sink clock offset; integer seconds then fractional. ---
    short_sink_time_cal_int  : IntegerType = field(default_factory=lambda: IntegerType('short_sink_time_cal_int', bits=32, enabled=True, required=True))   # integer seconds
    short_sink_time_cal_frac : IntegerType = field(default_factory=lambda: IntegerType('short_sink_time_cal_frac', bits=64, enabled=True, required=True))  # fractional seconds (2 words)

    def __post_init__(self):
        super().__post_init__()
        self.type_ = type(self).__name__
        self._dynamic_size = True

    @property
    def leading_words(self):
        return [f for f in self.fields if f.name in ('cif0', 'cif1')]

    @property
    def counted_lists(self):
        # No variable-length capability lists in the query packet.
        return []

    @property
    def scalar_fields(self):
        # No trailing scalar link parameters in the query packet.
        return []

    @property
    def short_fields(self):
        # Short-form Sink Time Calibration words (Table 4-25), used when CIF0 bit 31 = 1.
        return [f for f in self.fields if f.name.startswith('short_')]

    def validate_and_parse_mapping(self, **mapping):
        # As for SinkCapabilities: the long-form Query payload has no generated setters. It has no
        # CountedList subfields either, so every key here is a scalar and all are refused.
        _assign_subfields(self, mapping, 'sink_capabilities_query', consumed=False)

@dataclass
class SinkStatusReport(PackedStruct):
    """
    DIFI 1.3 Status Report Control payload [ISTO 4900 / DIFI v1.3.0, Table 4-29], info class 0x101.
    Disabled unless set in YAML via ``!SinkStatusReport``.

    After the controller ID the packet carries CIF0 + CIF1 indicator words (Table 4-29 words 12-13,
    both zero - no CIF data fields), then the Status Code Payload. This base form is the 15-word
    packet whose Status Code Payload is the 2-word Error Code Payload (Table 4-30 Word 1 packet
    errors + Word 2 sink errors / warnings / quantitative flags).

    Reuses the SinkCapabilities leading-words + scalar machinery (no capability lists, no short form).
    The optional 17/21-word quantitative-limit fields (Reference Level / Sample Rate / Bandwidth,
    gated by the Word-2 quantitative-flag bits) are a TODO extension.
    """
    name : str = 'sink_status_report'
    # --- Leading indicator words (Table 4-29 words 12-13), both zero for a status report. ---
    cif0 : IntegerType = field(default_factory=lambda: IntegerType('cif0', bits=32, enabled=True, required=True))
    cif1 : IntegerType = field(default_factory=lambda: IntegerType('cif1', bits=32, enabled=True, required=True))
    # --- Status Code Payload (Table 4-30 Words 1-2): 64-bit error/warning/quantitative-flag field. ---
    error_code_payload : ErrorCodePayload = field(default_factory=lambda: ErrorCodePayload(enabled=True, required=True))
    # --- Optional quantitative-limit fields (Table 4-30 Words 3-8 / Table 4-29 words 16-21). CUMULATIVE,
    #     gated by the Word-2 quantitative-flag bits of error_code_payload: bit 4 (reference_level_limit)
    #     adds Reference Level (W3-4 -> 17-word packet); bit 3 (sample_rate_bandwidth_limits) then adds
    #     Max Sample Rate (W5-6) + Max Bandwidth (W7-8) -> 21-word packet. Carried as raw 64-bit words;
    #     Reference Level packs max[63:48]|min[47:32]|res[31:16]|rsvd[15:0]. ---
    status_reference_level : IntegerType = field(default_factory=lambda: IntegerType('status_reference_level', bits=64, enabled=True, required=True))
    status_max_sample_rate : IntegerType = field(default_factory=lambda: IntegerType('status_max_sample_rate', bits=64, enabled=True, required=True))
    status_max_bandwidth   : IntegerType = field(default_factory=lambda: IntegerType('status_max_bandwidth', bits=64, enabled=True, required=True))

    def __post_init__(self):
        super().__post_init__()
        self.type_ = type(self).__name__
        self._dynamic_size = True

    @property
    def leading_words(self):
        return [f for f in self.fields if f.name in ('cif0', 'cif1')]

    @property
    def counted_lists(self):
        return []

    @property
    def scalar_fields(self):
        # Always-present Status Code Payload words after CIF0/CIF1 (just the Error Code Payload);
        # excludes the flag-gated optional quantitative fields (status_*).
        return [f for f in self.fields if f.enabled and f.name not in ('cif0', 'cif1')
                and not f.name.startswith('short_') and not f.name.startswith('status_')]

    @property
    def short_fields(self):
        return []

    @property
    def status_optional(self):
        # Optional quantitative fields appended after error_code_payload, in wire order. Each entry's
        # `gate_bit` is the error_code_payload word-2 bit that enables it; `group_start` marks a field
        # whose presence is decided by a new flag check (subsequent same-group fields follow it
        # unconditionally). Cumulative: bit 4 -> Reference Level; bit 3 -> Max Sample Rate + Bandwidth.
        return [
            {'field': self.status_reference_level, 'gate_bit': 4, 'group_start': True},
            {'field': self.status_max_sample_rate, 'gate_bit': 3, 'group_start': True},
            {'field': self.status_max_bandwidth,   'gate_bit': 3, 'group_start': False},
        ]

@dataclass
class CommandPacket(Packet):
    """
    Command base class
    """
    header : CommandHeader = field(default_factory=lambda: CommandHeader(enabled=True, required=True))
    message_id : IntegerType = field(default_factory=lambda: IntegerType('message_id', bits=32, enabled=True, required=True))
    controllee_id : ControlIdentifier = field(default_factory=lambda: ControlIdentifier('controllee_id'))
    controller_id : ControlIdentifier = field(default_factory=lambda: ControlIdentifier('controller_id'))
    cif_0 : CIF0 = field(default_factory=CIF0)
    cif_1 : CIF1 = field(default_factory=CIF1)
    cif_2 : CIF1 = field(default_factory=CIF2)
    cif_7 : CIF7 = field(default_factory=CIF7)
    # DIFI 1.3 optional fixed post-prologue payload (disabled unless set in YAML via !ErrorCodePayload)
    error_code_payload : ErrorCodePayload = field(default_factory=lambda: ErrorCodePayload())
    # DIFI 1.3 optional Sink Capabilities payload (disabled unless set in YAML via !SinkCapabilities)
    sink_capabilities : SinkCapabilities = field(default_factory=lambda: SinkCapabilities())
    # DIFI 1.3 optional Sink Capabilities Query payload (disabled unless set via !SinkCapabilitiesQuery)
    sink_capabilities_query : SinkCapabilitiesQuery = field(default_factory=lambda: SinkCapabilitiesQuery())
    # DIFI 1.3 optional Status Report payload (disabled unless set in YAML via !SinkStatusReport)
    sink_status_report : SinkStatusReport = field(default_factory=lambda: SinkStatusReport())

    def __post_init__(self):
        super().__post_init__()
        self.type_ = type(self).__name__
        self.stream_id.enabled = True
        self.stream_id.required = True

    def _parse_mapping(self, mapping):
        try:
            for key,val in mapping.items():
                if key == 'controllee_id':
                    self.controllee_id._parse_mapping(val)
                elif key == 'controller_id':
                    self.controller_id._parse_mapping(val)
                else:
                    self.__dict__[key] = val
        except:
            raise

@dataclass
class ControlPacket(CommandPacket):
    """
    Control Command Packet subtype
    """
    cam : ControlCAM = field(default_factory=lambda: ControlCAM(enabled=True, required=True))

    def __post_init__(self):
        super().__post_init__()
        self.type_ = type(self).__name__
        self.cif_0.enabled = True
        self.cif_0.required = True

    def _update_cam(self):
        if self.controllee_id.enabled:
            self.cam.controllee_enable.enabled = True
            self.cam.controllee_enable.required = True
            self.cam.controllee_enable.value = True
            self.cam.controllee_format.enabled = True
            self.cam.controllee_format.required = True
            self.cam.controllee_format.value = self.controllee_id.format
        if self.controller_id.enabled:
            self.cam.controller_enable.enabled = True
            self.cam.controller_enable.required = True
            self.cam.controller_enable.value = True
            self.cam.controller_format.enabled = True
            self.cam.controller_format.required = True
            self.cam.controller_format.value = self.controller_id.format

    @property
    def is_control(self):
        return True

    @property
    def is_control_v(self):
        return self.cam.req_v.enabled

    @property
    def is_control_x(self):
        return self.cam.req_x.enabled

    @property
    def is_control_s(self):
        return self.cam.req_s.enabled

    @property
    def warnings_enabled(self):
        return self.cam.req_w.value

    @property
    def errors_enabled(self):
        return self.cam.req_er.value

@dataclass
class ExtensionControlPacket(ControlPacket):
    """
    Extension Control Command Packet subtype
    """
    def __post_init__(self):
        super().__post_init__()
        self.header.packet_type.value = PacketType.EXTENSION_COMMAND
        # A generic VITA 49.2 Extension Command has a user-defined payload and no CIF indicator
        # words, so they stay disabled here. The DIFI 1.3 extension commands do carry them, but the
        # two backends already differ on how: the VHDL backend emits them from the payload's
        # leading_words, so enabling the packet-level CIFs here would give it a SECOND, duplicate
        # pair. The C++ backend, which has no leading_words support, enables them for itself in
        # CppPacket.__init__ instead.
        self.cif_0.enabled = False
        self.cif_0.required = False

@dataclass
class WarningErrorFields(PackedStruct):
    """
    Warning and Error Response Fields [8.4.1.2.1]
    """
    name : str = 'warning_error_fields'
    field_not_executed : BooleanType = field(default_factory=lambda: BooleanType('field_not_executed', packed_tag=PackedTag(31,1,0,0)))
    device_failure : BooleanType = field(default_factory=lambda: BooleanType('device_failure', packed_tag=PackedTag(30,1,0,0)))
    erroneuous_field : BooleanType = field(default_factory=lambda: BooleanType('erroneuous_field', packed_tag=PackedTag(29,1,0,0)))
    parameter_out_of_range : BooleanType = field(default_factory=lambda: BooleanType('parameter_out_of_range', packed_tag=PackedTag(28,1,0,0)))
    parameter_unsupported_precision : BooleanType = field(default_factory=lambda:BooleanType('parameter_unsupported_precision', packed_tag=PackedTag(27,1,0,0)))
    field_value_invalid : BooleanType = field(default_factory=lambda: BooleanType('field_value_invalid', packed_tag=PackedTag(26,1,0,0)))
    timestamp_problem : BooleanType = field(default_factory=lambda: BooleanType('timestamp_problem', packed_tag=PackedTag(25,1,0,0)))
    hazardous_power_levels : BooleanType = field(default_factory=lambda: BooleanType('hazardous_power_levels', packed_tag=PackedTag(24,1,0,0)))
    distortion : BooleanType = field(default_factory=lambda: BooleanType('distortion', packed_tag=PackedTag(23,1,0,0)))
    in_band_power_compliance : BooleanType = field(default_factory=lambda: BooleanType('in_band_power_compliance', packed_tag=PackedTag(22,1,0,0)))
    out_of_band_power_compliance : BooleanType = field(default_factory=lambda: BooleanType('out_of_band_power_compliance', packed_tag=PackedTag(21,1,0,0)))
    cosite_interference : BooleanType = field(default_factory=lambda: BooleanType('cosite_interference', packed_tag=PackedTag(20,1,0,0)))
    regional_interference : BooleanType = field(default_factory=lambda: BooleanType('regional_interference', packed_tag=PackedTag(19,1,0,0)))
    packed_0 : PackedType = field(default_factory=lambda: PackedType('packed_0', bits=32, packed_tag=PackedTag(0,32,0)))

    def __post_init__(self):
        super().__post_init__()
        self.bits = 32

@dataclass
class WEIF0(CIF):
    """
    Warning/Error Indicator 0 Enables
    """
    name : str = 'weif_0'
    reference_point_id : CIFEnableType = field(default_factory=lambda: CIFEnableType('reference_point_id', type_=WarningErrorFields(), packed_tag=PackedTag(30,1,0,0)))
    bandwidth : CIFEnableType = field(default_factory=lambda: CIFEnableType('bandwidth', type_=WarningErrorFields(), packed_tag=PackedTag(29,1,0,0)))
    if_ref_frequency : CIFEnableType = field(default_factory=lambda: CIFEnableType('if_ref_frequency', type_=WarningErrorFields(), packed_tag=PackedTag(28,1,0,0)))
    rf_ref_frequency : CIFEnableType = field(default_factory=lambda: CIFEnableType('rf_ref_frequency', type_=WarningErrorFields(), packed_tag=PackedTag(27,1,0,0)))
    rf_frequency_offset : CIFEnableType = field(default_factory=lambda: CIFEnableType('rf_frequency_offset', type_=WarningErrorFields(), packed_tag=PackedTag(26,1,0,0)))
    if_band_offset : CIFEnableType = field(default_factory=lambda: CIFEnableType('if_band_offset', type_=WarningErrorFields(), packed_tag=PackedTag(25,1,0,0)))
    reference_level : CIFEnableType = field(default_factory=lambda: CIFEnableType('reference_level', type_=WarningErrorFields(), packed_tag=PackedTag(24,1,0,0)))
    gain : CIFEnableType = field(default_factory=lambda: CIFEnableType('gain', type_=WarningErrorFields(), packed_tag=PackedTag(23,1,0,0)))
    over_range_count : CIFEnableType = field(default_factory=lambda: CIFEnableType('over_range_count', type_=WarningErrorFields(), packed_tag=PackedTag(22,1,0,0)))
    sample_rate : CIFEnableType = field(default_factory=lambda: CIFEnableType('sample_rate', type_=WarningErrorFields(), packed_tag=PackedTag(21,1,0,0)))
    timestamp_adjustment : CIFEnableType = field(default_factory=lambda: CIFEnableType('timestamp_adjustment', type_=WarningErrorFields(), packed_tag=PackedTag(20,1,0,0)))
    timestamp_calibration_time : CIFEnableType = field(default_factory=lambda: CIFEnableType('timestamp_calibration_time', type_=WarningErrorFields(), packed_tag=PackedTag(19,1,0,0)))
    temperature : CIFEnableType = field(default_factory=lambda: CIFEnableType('temperature', type_=WarningErrorFields(), packed_tag=PackedTag(18,1,0,0)))
    device_id : CIFEnableType = field(default_factory=lambda: CIFEnableType('device_id', type_=WarningErrorFields(), packed_tag=PackedTag(17,1,0,0)))
    state_event_indicators : CIFEnableType = field(default_factory=lambda: CIFEnableType('state_event_indicators', type_=WarningErrorFields(), packed_tag=PackedTag(16,1,0,0)))
    signal_data_format : CIFEnableType = field(default_factory=lambda: CIFEnableType('signal_data_format', type_=WarningErrorFields(), packed_tag=PackedTag(15,1,0,0)))
    formatted_gps : CIFEnableType = field(default_factory=lambda: CIFEnableType('formatted_gps', type_=WarningErrorFields(), packed_tag=PackedTag(14,1,0,0)))
    formatted_ins : CIFEnableType = field(default_factory=lambda: CIFEnableType('formatted_ins', type_=WarningErrorFields(), packed_tag=PackedTag(13,1,0,0)))
    ecef_ephemeris : CIFEnableType = field(default_factory=lambda: CIFEnableType('ecef_ephemeris', type_=WarningErrorFields(), packed_tag=PackedTag(12,1,0,0)))
    relative_ephemeris : CIFEnableType = field(default_factory=lambda: CIFEnableType('relative_ephemeris', type_=WarningErrorFields(), packed_tag=PackedTag(11,1,0,0)))
    ephermis_ref_id : CIFEnableType = field(default_factory=lambda: CIFEnableType('ephermis_ref_id', type_=WarningErrorFields(), packed_tag=PackedTag(10,1,0,0)))
    gps_ascii : CIFEnableType = field(default_factory=lambda: CIFEnableType('gps_ascii', type_=WarningErrorFields(), packed_tag=PackedTag(9,1,0,0)))
    context_association_lists : CIFEnableType = field(default_factory=lambda: CIFEnableType('context_association_lists', type_=WarningErrorFields(), packed_tag=PackedTag(8,1,0,0)))
    packed_0 : PackedType = field(default_factory=lambda: PackedType('packed_0', bits=32, packed_tag=PackedTag(0,32,0)))

@dataclass
class WIF0(WEIF0):
    """
    Warning Indicator 0 Enables
    """
    wif_7_enable : CIFEnableType = field(default_factory=lambda: CIFEnableType('wif_7_enable', indicator_only=True, packed_tag=PackedTag(7,1,0,0)))
    wif_3_enable : CIFEnableType = field(default_factory=lambda: CIFEnableType('wif_3_enable', indicator_only=True, packed_tag=PackedTag(3,1,0,0)))
    wif_2_enable : CIFEnableType = field(default_factory=lambda: CIFEnableType('wif_2_enable', indicator_only=True, packed_tag=PackedTag(2,1,0,0)))
    wif_1_enable : CIFEnableType = field(default_factory=lambda: CIFEnableType('wif_1_enable', indicator_only=True, packed_tag=PackedTag(1,1,0,0)))

@dataclass
class EIF0(WEIF0):
    """
    Error Indicator 0 Enables
    """
    eif_7_enable : CIFEnableType = field(default_factory=lambda: CIFEnableType('eif_7_enable', indicator_only=True, packed_tag=PackedTag(7,1,0,0)))
    eif_3_enable : CIFEnableType = field(default_factory=lambda: CIFEnableType('eif_3_enable', indicator_only=True, packed_tag=PackedTag(3,1,0,0)))
    eif_2_enable : CIFEnableType = field(default_factory=lambda: CIFEnableType('eif_2_enable', indicator_only=True, packed_tag=PackedTag(2,1,0,0)))
    eif_1_enable : CIFEnableType = field(default_factory=lambda: CIFEnableType('eif_1_enable', indicator_only=True, packed_tag=PackedTag(1,1,0,0)))

@dataclass
class WEIF1(CIF):
    """
    Warning/Error Indicator 1 Enables
    """
    name : str = 'weif1'
    phase_offset : CIFEnableType = field(default_factory=lambda: CIFEnableType('phase_offset', type_=WarningErrorFields(), packed_tag=PackedTag(31,1,0,0)))
    polarization : CIFEnableType = field(default_factory=lambda: CIFEnableType('polarization', type_=WarningErrorFields(), packed_tag=PackedTag(30,1,0,0)))
    pointing_vector : CIFEnableType = field(default_factory=lambda: CIFEnableType('pointing_vector', type_=WarningErrorFields(), packed_tag=PackedTag(29,1,0,0)))
    pointing_vector_structure : CIFEnableType = field(default_factory=lambda: CIFEnableType('pointing_vector_structure', type_=WarningErrorFields(), packed_tag=PackedTag(28,1,0,0)))
    spatial_scan_type : CIFEnableType = field(default_factory=lambda: CIFEnableType('spatial_scan_type', type_=WarningErrorFields(), packed_tag=PackedTag(27,1,0,0)))
    spatial_reference_type : CIFEnableType = field(default_factory=lambda: CIFEnableType('spatial_reference_type', type_=WarningErrorFields(), packed_tag=PackedTag(26,1,0,0)))
    beam_width : CIFEnableType = field(default_factory=lambda: CIFEnableType('beam_width', type_=WarningErrorFields(), packed_tag=PackedTag(25,1,0,0)))
    range : CIFEnableType = field(default_factory=lambda: CIFEnableType('range', type_=WarningErrorFields(), packed_tag=PackedTag(24,1,0,0)))
    ebno_ber : CIFEnableType = field(default_factory=lambda: CIFEnableType('ebno_ber', type_=WarningErrorFields(), packed_tag=PackedTag(20,1,0,0)))
    threshold : CIFEnableType = field(default_factory=lambda: CIFEnableType('threshold', type_=WarningErrorFields(), packed_tag=PackedTag(19,1,0,0)))
    compression_point : CIFEnableType = field(default_factory=lambda: CIFEnableType('compression_point', type_=WarningErrorFields(), packed_tag=PackedTag(18,1,0,0)))
    intercept_points : CIFEnableType = field(default_factory=lambda: CIFEnableType('intercept_points', type_=WarningErrorFields(), packed_tag=PackedTag(17,1,0,0)))
    snr_noise_figure : CIFEnableType = field(default_factory=lambda: CIFEnableType('snr_noise_figure', type_=WarningErrorFields(), packed_tag=PackedTag(16,1,0,0)))
    aux_frequency : CIFEnableType = field(default_factory=lambda: CIFEnableType('aux_frequency', type_=WarningErrorFields(), packed_tag=PackedTag(15,1,0,0)))
    aux_gain : CIFEnableType = field(default_factory=lambda: CIFEnableType('aux_gain', type_=WarningErrorFields(), packed_tag=PackedTag(14,1,0,0)))
    aux_bandwidth : CIFEnableType = field(default_factory=lambda: CIFEnableType('aux_bandwidth', type_=WarningErrorFields(), packed_tag=PackedTag(13,1,0,0)))
    array_of_cifs : CIFEnableType = field(default_factory=lambda: CIFEnableType('array_of_cifs', type_=WarningErrorFields(), packed_tag=PackedTag(11,1,0,0)))
    spectrum : CIFEnableType = field(default_factory=lambda: CIFEnableType('spectrum', type_=WarningErrorFields(), packed_tag=PackedTag(10,1,0,0)))
    sector_step_scan : CIFEnableType = field(default_factory=lambda: CIFEnableType('sector_step_scan', type_=WarningErrorFields(), packed_tag=PackedTag(9,1,0,0)))
    index_list : CIFEnableType = field(default_factory=lambda: CIFEnableType('index_list', type_=WarningErrorFields(), packed_tag=PackedTag(7,1,0,0)))
    discrete_io_32 : CIFEnableType = field(default_factory=lambda: CIFEnableType('discrete_io_32', type_=WarningErrorFields(), packed_tag=PackedTag(6,1,0,0)))
    discrete_io_64 : CIFEnableType = field(default_factory=lambda: CIFEnableType('discrete_io_64', type_=WarningErrorFields(), packed_tag=PackedTag(5,1,0,0)))
    health_status : CIFEnableType = field(default_factory=lambda: CIFEnableType('health_status', type_=WarningErrorFields(), packed_tag=PackedTag(4,1,0,0)))
    v49_spec_compliance : CIFEnableType = field(default_factory=lambda: CIFEnableType('v49_spec_compliance', type_=WarningErrorFields(), packed_tag=PackedTag(3,1,0,0)))
    version_information : CIFEnableType = field(default_factory=lambda: CIFEnableType('version_information', type_=WarningErrorFields(), packed_tag=PackedTag(2,1,0,0)))
    buffer_size : CIFEnableType = field(default_factory=lambda: CIFEnableType('buffer_size', type_=WarningErrorFields(), packed_tag=PackedTag(1,1,0,0)))
    packed_0 : PackedType = field(default_factory=lambda: PackedType('packed_0', bits=32, packed_tag=PackedTag(0,32,0)))

@dataclass
class WEIF2(CIF):
    """
    Warning/Error Indicator 2 Enables
    """
    name : str = 'weif2'
    bind : CIFEnableType = field(default_factory=lambda: CIFEnableType('bind', type_=WarningErrorFields(), packed_tag=PackedTag(31,1,0,0)))
    cited_sid : CIFEnableType = field(default_factory=lambda: CIFEnableType('cited_sid', type_=WarningErrorFields(), packed_tag=PackedTag(30,1,0,0)))
    sibling_sid : CIFEnableType = field(default_factory=lambda: CIFEnableType('sibling_sid', type_=WarningErrorFields(), packed_tag=PackedTag(29,1,0,0)))
    parent_sid : CIFEnableType = field(default_factory=lambda: CIFEnableType('parent_sid', type_=WarningErrorFields(), packed_tag=PackedTag(28,1,0,0)))
    child_sid : CIFEnableType = field(default_factory=lambda: CIFEnableType('child_sid', type_=WarningErrorFields(), packed_tag=PackedTag(27,1,0,0)))
    cited_message_id : CIFEnableType = field(default_factory=lambda: CIFEnableType('cited_message_id', type_=WarningErrorFields(), packed_tag=PackedTag(26,1,0,0)))
    controllee_id : CIFEnableType = field(default_factory=lambda: CIFEnableType('controllee_id', type_=WarningErrorFields(), packed_tag=PackedTag(25,1,0,0)))
    controllee_uuid : CIFEnableType = field(default_factory=lambda: CIFEnableType('controllee_uuid', type_=WarningErrorFields(), packed_tag=PackedTag(24,1,0,0)))
    controller_id : CIFEnableType = field(default_factory=lambda: CIFEnableType('controller_id', type_=WarningErrorFields(), packed_tag=PackedTag(23,1,0,0)))
    controller_uuid : CIFEnableType = field(default_factory=lambda: CIFEnableType('controller_uuid', type_=WarningErrorFields(), packed_tag=PackedTag(22,1,0,0)))
    information_source : CIFEnableType = field(default_factory=lambda: CIFEnableType('information_source', type_=WarningErrorFields(), packed_tag=PackedTag(21,1,0,0)))
    track_id : CIFEnableType = field(default_factory=lambda: CIFEnableType('track_id', type_=WarningErrorFields(), packed_tag=PackedTag(20,1,0,0)))
    country_code : CIFEnableType = field(default_factory=lambda: CIFEnableType('country_code', type_=WarningErrorFields(), packed_tag=PackedTag(19,1,0,0)))
    operator_ : CIFEnableType = field(default_factory=lambda: CIFEnableType('operator_', type_=WarningErrorFields(), packed_tag=PackedTag(18,1,0,0)))
    platform_class : CIFEnableType = field(default_factory=lambda: CIFEnableType('platform_class', type_=WarningErrorFields(), packed_tag=PackedTag(17,1,0,0)))
    platform_instance : CIFEnableType = field(default_factory=lambda: CIFEnableType('platform_instance', type_=WarningErrorFields(), packed_tag=PackedTag(16,1,0,0)))
    platform_display : CIFEnableType = field(default_factory=lambda: CIFEnableType('platform_display', type_=WarningErrorFields(), packed_tag=PackedTag(15,1,0,0)))
    ems_device_class : CIFEnableType = field(default_factory=lambda: CIFEnableType('ems_device_class', type_=WarningErrorFields(), packed_tag=PackedTag(14,1,0,0)))
    ems_device_type : CIFEnableType = field(default_factory=lambda: CIFEnableType('ems_device_type', type_=WarningErrorFields(), packed_tag=PackedTag(13,1,0,0)))
    ems_device_instance : CIFEnableType = field(default_factory=lambda: CIFEnableType('ems_device_instance', type_=WarningErrorFields(), packed_tag=PackedTag(12,1,0,0)))
    modulation_class : CIFEnableType = field(default_factory=lambda: CIFEnableType('modulation_class', type_=WarningErrorFields(), packed_tag=PackedTag(11,1,0,0)))
    modulation_type : CIFEnableType = field(default_factory=lambda: CIFEnableType('modulation_type', type_=WarningErrorFields(), packed_tag=PackedTag(10,1,0,0)))
    function_id : CIFEnableType = field(default_factory=lambda: CIFEnableType('function_id', type_=WarningErrorFields(), packed_tag=PackedTag(9,1,0,0)))
    mode_id : CIFEnableType = field(default_factory=lambda: CIFEnableType('mode_id', type_=WarningErrorFields(), packed_tag=PackedTag(8,1,0,0)))
    event_id : CIFEnableType = field(default_factory=lambda: CIFEnableType('event_id', type_=WarningErrorFields(), packed_tag=PackedTag(7,1,0,0)))
    function_priority_id : CIFEnableType = field(default_factory=lambda: CIFEnableType('function_priority_id', type_=WarningErrorFields(), packed_tag=PackedTag(6,1,0,0)))
    communication_priority_id : CIFEnableType = field(default_factory=lambda: CIFEnableType('communication_priority_id', type_=WarningErrorFields(), packed_tag=PackedTag(5,1,0,0)))
    rf_footprint : CIFEnableType = field(default_factory=lambda: CIFEnableType('rf_footprint', type_=WarningErrorFields(), packed_tag=PackedTag(4,1,0,0)))
    rf_footprint_range : CIFEnableType = field(default_factory=lambda: CIFEnableType('rf_footprint_range', type_=WarningErrorFields(), packed_tag=PackedTag(3,1,0,0)))
    packed_0 : PackedType = field(default_factory=lambda: PackedType('packed_0', bits=32, packed_tag=PackedTag(0,32,0)))

@dataclass
class AcknowledgePacket(CommandPacket):
    """
    Acknowledge Command Packet subtype
    """
    cam : AcknowledgeCAM = field(default_factory=lambda: AcknowledgeCAM(enabled=True, required=True))
    wif_0 : WIF0 = field(default_factory=lambda: WIF0('wif_0'))
    wif_1 : WEIF1 = field(default_factory=lambda: WEIF1('wif_1'))
    wif_2 : WEIF2 = field(default_factory=lambda: WEIF2('wif_2'))
    eif_0 : EIF0 = field(default_factory=lambda: EIF0('eif_0'))
    eif_1 : WEIF1 = field(default_factory=lambda: WEIF1('eif_1'))
    eif_2 : WEIF2 = field(default_factory=lambda: WEIF2('eif_2'))
    responds_to: str = field(default_factory=str)

    def __post_init__(self):
        super().__post_init__()
        self.type_ = type(self).__name__
        self.header.acknowledge_packet.value = True

    def update_from_control(self, ctrl_packet):
        # Update Header
        self.header.class_id_enable = ctrl_packet.header.class_id_enable
        self.header.tsi = ctrl_packet.header.tsi
        self.header.tsf = ctrl_packet.header.tsf
        # Update Stream ID
        self.stream_id = ctrl_packet.stream_id
        # Class ID should be set in the YAML. Only inherit the control packet's class id when the
        # ack did not define its own; otherwise the ack keeps its own packet code (e.g. DIFI 1.3
        # Sink Capabilities Response 0x8 responding to a Query 0x7) so its TDEST stays distinct.
        if not self.class_id.enabled:
            self.class_id = ctrl_packet.class_id
        # Update Timestamps
        self.timestamp = ctrl_packet.timestamp
        # Update CAM
        for field in ctrl_packet.cam.fields:
            ack_cam_field = None
            if field.name == 'req_v':
                ack_cam_field = self.cam.ack_v.name
            elif field.name == 'req_x':
                ack_cam_field = self.cam.ack_x.name
            elif field.name == 'req_s':
                ack_cam_field = self.cam.ack_s.name
            elif field.name == 'req_w':
                ack_cam_field = self.cam.ack_w.name
            elif field.name == 'req_er':
                ack_cam_field = self.cam.ack_er.name
            else:
                self.cam.__dict__[field.name] = field
            if ack_cam_field:
                self.cam.__dict__[ack_cam_field].enabled = field.enabled
                # self.cam.__dict__[ack_cam_field].required = field.required
                self.cam.__dict__[ack_cam_field].value = field.value
        # Update Control Identifiers
        self.controllee_id = ctrl_packet.controllee_id
        self.controller_id = ctrl_packet.controller_id
        # Update Warning/Error Fields
        if ctrl_packet.cif_0.enabled:
            if self.is_ack_s:
                self.cif_0 = ctrl_packet.cif_0
            if self.is_ack_v or self.is_ack_x:
                self.wif_0.enabled = True
                self.eif_0.enabled = True
                for field in ctrl_packet.cif_0.fields:
                    if field.name in [f.name for f in self.wif_0.fields] and field.enabled:
                        self.wif_0.__dict__[field.name].enabled = True
                        self.eif_0.__dict__[field.name].enabled = True
        if ctrl_packet.cif_1.enabled:
            if self.is_ack_s:
                self.cif_1 = ctrl_packet.cif_1
            if self.is_ack_v or self.is_ack_x:
                self.wif_1.enabled = True
                self.eif_1.enabled = True
                for field in ctrl_packet.cif_1.fields:
                    if field.name in [f.name for f in self.wif_1.fields] and field.enabled:
                        self.wif_1.__dict__[field.name].enabled = True
                        self.eif_1.__dict__[field.name].enabled = True
        if ctrl_packet.cif_2.enabled:
            if self.is_ack_s:
                self.cif_2 = ctrl_packet.cif_2
            if self.is_ack_v or self.is_ack_x:
                self.wif_2.enabled = True
                self.eif_2.enabled = True
                for field in ctrl_packet.cif_2.fields:
                    if field.name in [f.name for f in self.wif_2.fields] and field.enabled:
                        self.wif_2.__dict__[field.name].enabled = True
                        self.eif_2.__dict__[field.name].enabled = True

    def _validate(self, mapping):
        for field in mapping:
            if not field in [f.name for f in self.fields] and field != 'responds_to':
                raise ValueError('invalid field provided: ' + field)

    @property
    def is_ack(self):
        return True

    @property
    def is_ack_v(self):
        return self.cam.ack_v.enabled

    @property
    def is_ack_x(self):
        return self.cam.ack_x.enabled

    @property
    def is_ack_s(self):
        return self.cam.ack_s.enabled

    @property
    def warnings_enabled(self):
        return self.cam.ack_w.value

    @property
    def errors_enabled(self):
        return self.cam.ack_er.value

@dataclass
class ExtensionAcknowledgePacket(AcknowledgePacket):
    """
    Extension Acknowledge Command Packet subtype
    """
    def __post_init__(self):
        super().__post_init__()
        self.header.packet_type.value = PacketType.EXTENSION_COMMAND
