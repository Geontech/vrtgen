/*
 * Copyright (C) 2026 Geon Technologies, LLC
 *
 * This file is part of vrtgen.
 *
 * vrtgen is free software: you can redistribute it and/or modify it under the
 * terms of the GNU Lesser General Public License as published by the Free
 * Software Foundation, either version 3 of the License, or (at your option)
 * any later version.
 *
 * vrtgen is distributed in the hope that it will be useful, but WITHOUT ANY
 * WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
 * FOR A PARTICULAR PURPOSE.  See the GNU Lesser General Public License for
 * more details.
 *
 * You should have received a copy of the GNU Lesser General Public License
 * along with this program.  If not, see http://www.gnu.org/licenses/.
 */

/*
 * DIFI 1.3 dual-form packets: switching a 0x8 Sink Capabilities Response between its long and
 * short wire forms (CIF 0 bit 31, Table 4-19).
 *
 * The long form carries the Table 4-26 capability table after CIF 1; the short form has no room
 * for it. Going long -> short -> long must therefore preserve the table, which the implementation
 * does by saving the payload bytes on the way down and restoring them on the way up. Before that
 * existed the restore stopped at CIF 1 and the trailing resize TRUNCATED the packet, dropping the
 * whole table.
 */
#include "catch.hpp"

#include "difi13_caps/sink_capabilities_response_ack.hpp"
#include "difi13_caps/sink_capabilities_query_control.hpp"

#include <cstring>
#include <span>
#include <vector>

using namespace difi13_caps_ns::packets;

namespace {

uint32_t rd_be(const std::vector<uint8_t>& v, std::size_t p)
{
    return (uint32_t(v[p]) << 24) | (uint32_t(v[p+1]) << 16) | (uint32_t(v[p+2]) << 8) | v[p+3];
}

void wr_be(std::vector<uint8_t>& v, std::size_t p, uint32_t x)
{
    v[p] = uint8_t(x >> 24); v[p+1] = uint8_t(x >> 16);
    v[p+2] = uint8_t(x >> 8); v[p+3] = uint8_t(x);
}

// data() is non-const on the generated packet classes, so this cannot take a const reference.
std::vector<uint8_t> bytes_of(SinkCapabilitiesResponseAck& p)
{
    const auto d = p.data();
    return std::vector<uint8_t>(d.begin(), d.end());
}

//! The default-constructed long form, used as the base layout for the hand-built wire packets.
std::vector<uint8_t> empty_long()
{
    SinkCapabilitiesResponseAck p;
    return bytes_of(p);
}

/*!
 * Locate the capability table in a default-constructed long form.
 *
 * Lists 2..5 are lo15_flag and the constructor seeds them 0x00008000 (bit 15 = DISCRETE, zero
 * entries), so the first such word marks list 2. List 0 (supported_information_classes, hi16) sits
 * two words before it and list 1 (supported_reference_points, lo16) one word before.
 */
std::size_t first_flag_word(const std::vector<uint8_t>& long0)
{
    for (std::size_t i = 0; i + 4 <= long0.size(); i += 4) {
        if (rd_be(long0, i) == 0x00008000u) { return i; }
    }
    return 0;
}

//! Build a long-form wire packet carrying 2 information classes and 1 reference point.
std::vector<uint8_t> populated_wire()
{
    const auto long0 = empty_long();
    const auto flag  = first_flag_word(long0);
    REQUIRE(flag >= 8);
    const std::size_t ic = flag - 8;

    std::vector<uint8_t> w(long0.begin(), long0.begin() + static_cast<std::ptrdiff_t>(ic));
    // info classes, hi16: count in [31:16], entry 0 in [15:0]; entry 1 in [31:16] of the next word.
    w.resize(w.size() + 4); wr_be(w, ic,      (2u << 16) | 0x0101u);
    w.resize(w.size() + 4); wr_be(w, ic + 4,  (0x0100u << 16));
    // reference points, lo16: count in [15:0] of its own word; entry 0 is the next whole word.
    w.resize(w.size() + 4); wr_be(w, ic + 8,  1u);
    w.resize(w.size() + 4); wr_be(w, ic + 12, 100u);
    // the untouched remainder: the lo15_flag seeds and the trailing scalars
    w.insert(w.end(), long0.begin() + static_cast<std::ptrdiff_t>(flag), long0.end());
    // two words longer than the empty form, so correct the header packet_size (header[15:0])
    wr_be(w, 0, (rd_be(w, 0) & 0xFFFF0000u) | uint32_t(w.size() / 4));
    return w;
}

} // namespace

TEST_CASE("DIFI 1.3 0x8 form switching", "[difi13][sink_capabilities][4.26]")
{
    SECTION("an empty capability table survives a long -> short -> long round trip")
    {
        SinkCapabilitiesResponseAck packet;
        const auto long0 = bytes_of(packet);
        CHECK_FALSE(packet.short_form());

        packet.short_form(true);
        const auto shortf = bytes_of(packet);
        CHECK(shortf.size() < long0.size());

        packet.short_form(false);
        // Before the payload was saved and restored this came back truncated at CIF 1.
        CHECK(bytes_of(packet).size() == long0.size());
        CHECK(bytes_of(packet) == long0);

        // Stable across repeated cycles, not just the first.
        packet.short_form(true);
        packet.short_form(false);
        CHECK(bytes_of(packet) == long0);
    }

    SECTION("the form is recovered from a received packet")
    {
        const auto long0 = empty_long();
        SinkCapabilitiesResponseAck from_long{ std::span<const uint8_t>(long0) };
        CHECK_FALSE(from_long.short_form());

        SinkCapabilitiesResponseAck tmp;
        tmp.short_form(true);
        const auto shortf = bytes_of(tmp);
        SinkCapabilitiesResponseAck from_short{ std::span<const uint8_t>(shortf) };
        CHECK(from_short.short_form());
    }

    SECTION("a packet that never held a long form seeds an empty table rather than truncating")
    {
        SinkCapabilitiesResponseAck tmp;
        tmp.short_form(true);
        const auto shortf = bytes_of(tmp);

        SinkCapabilitiesResponseAck packet{ std::span<const uint8_t>(shortf) };
        packet.short_form(false);
        CHECK(bytes_of(packet).size() == empty_long().size());
        CHECK(packet.supported_information_classes().empty());
    }

    SECTION("a POPULATED capability table survives the round trip")
    {
        // The decisive case: saving the bytes only matters if real content comes back.
        const auto wire = populated_wire();
        SinkCapabilitiesResponseAck packet{ std::span<const uint8_t>(wire) };

        const auto classes_before = packet.supported_information_classes();
        const auto points_before  = packet.supported_reference_points();
        const auto timeout_before = packet.link_active_timeout_period();
        REQUIRE(classes_before.size() == 2);
        CHECK(classes_before[0] == 0x0101);
        CHECK(classes_before[1] == 0x0100);
        REQUIRE(points_before.size() == 1);
        CHECK(points_before[0] == 100);

        const auto before = bytes_of(packet);

        packet.short_form(true);
        CHECK(packet.supported_information_classes().empty());

        packet.short_form(false);
        CHECK(bytes_of(packet).size() == before.size());
        CHECK(bytes_of(packet) == before);

        // Not just the buffer: the derived offsets and counts were rebuilt by the walk.
        CHECK(packet.supported_information_classes() == classes_before);
        CHECK(packet.supported_reference_points() == points_before);
        CHECK(packet.link_active_timeout_period() == timeout_before);
    }

    SECTION("RANGE-form lists survive the round trip")
    {
        // The other length-derivation path in the capability walk. supported_sample_rates uses the
        // 'fixed' range layout (count word + 6 min/max/res words + 1 ratio word); supported_if_ref_
        // frequencies uses 'counted' (count word + n * 6). Both are one word when discrete+empty,
        // so this grows the table by 7 + 6 words and shifts every later offset.
        const auto long0 = empty_long();
        const auto flag  = first_flag_word(long0);
        REQUIRE(flag >= 8);

        std::vector<uint8_t> w(long0.begin(), long0.begin() + static_cast<std::ptrdiff_t>(flag));
        auto push = [&w](uint32_t x) { w.resize(w.size() + 4); wr_be(w, w.size() - 4, x); };
        push(0x00000000u);                             // sample rates: RANGE (bit 15 clear)
        push(0x00000000u); push(0x01000000u);          //   min
        push(0x00000000u); push(0x08000000u);          //   max
        push(0x00000000u); push(0x00100000u);          //   resolution
        push(0x00018000u);                             //   min SR:BW ratio
        push(0x00000001u);                             // if ref freqs: RANGE, one triple
        push(0x00000000u); push(0x11111111u);          //   min
        push(0x00000000u); push(0x22222222u);          //   max
        push(0x00000000u); push(0x00001000u);          //   resolution
        w.insert(w.end(), long0.begin() + static_cast<std::ptrdiff_t>(flag + 8), long0.end());
        wr_be(w, 0, (rd_be(w, 0) & 0xFFFF0000u) | uint32_t(w.size() / 4));
        REQUIRE(w.size() == long0.size() + 52);

        SinkCapabilitiesResponseAck packet{ std::span<const uint8_t>(w) };
        const auto timeout_before = packet.link_active_timeout_period();
        CHECK(packet.supported_sample_rates().empty());   // range form exposes no entry vector
        const auto before = bytes_of(packet);

        packet.short_form(true);
        packet.short_form(false);
        CHECK(bytes_of(packet) == before);
        CHECK(packet.link_active_timeout_period() == timeout_before);
    }
}

TEST_CASE("DIFI 1.3 0x8 form switching is idempotent", "[difi13][sink_capabilities][4.26]")
{
    // A redundant switch must not re-lay out the packet. Without the no-op guard, short_form(false)
    // on a packet ALREADY in the long form rebuilt the table from the saved payload -- or, with
    // nothing saved, seeded it empty -- silently discarding a table parsed off the wire.
    const auto wire = populated_wire();

    SECTION("a redundant short_form(false) leaves a parsed long form untouched")
    {
        SinkCapabilitiesResponseAck packet{ std::span<const uint8_t>(wire) };
        REQUIRE(packet.supported_information_classes().size() == 2);
        const auto before = bytes_of(packet);

        packet.short_form(false);

        CHECK(bytes_of(packet) == before);
        CHECK(packet.supported_information_classes().size() == 2);
    }

    SECTION("a redundant short_form(false) after a round trip is also stable")
    {
        SinkCapabilitiesResponseAck packet{ std::span<const uint8_t>(wire) };
        packet.short_form(true);
        packet.short_form(false);
        const auto restored = bytes_of(packet);

        packet.short_form(false);

        CHECK(bytes_of(packet) == restored);
    }

    SECTION("a redundant short_form(true) does not overwrite the saved payload")
    {
        SinkCapabilitiesResponseAck packet{ std::span<const uint8_t>(wire) };
        packet.short_form(true);
        const auto shortf = bytes_of(packet);

        packet.short_form(true);
        CHECK(bytes_of(packet) == shortf);

        packet.short_form(false);
        CHECK(packet.supported_information_classes().size() == 2);
    }

    SECTION("a copy carries the saved payload")
    {
        SinkCapabilitiesResponseAck packet{ std::span<const uint8_t>(wire) };
        packet.short_form(true);

        SinkCapabilitiesResponseAck copy = packet;
        copy.short_form(false);
        CHECK(copy.supported_information_classes().size() == 2);
    }
}

TEST_CASE("DIFI 1.3 0x7 query form switching", "[difi13][sink_capabilities_query][4.19]")
{
    // The 0x7 is dual-form but carries no capability table, so it exercises only the shared
    // form-switch logic. Its sizes must stay stable across any sequence of switches.
    SinkCapabilitiesQueryControl packet;
    auto size_of = [&packet] {
        const auto d = packet.data();
        return std::vector<uint8_t>(d.begin(), d.end()).size();
    };

    const auto long_size = size_of();
    packet.short_form(true);
    const auto short_size = size_of();
    CHECK(short_size != long_size);

    packet.short_form(false);
    CHECK(size_of() == long_size);

    packet.short_form(false);          // redundant
    CHECK(size_of() == long_size);

    packet.short_form(true);
    packet.short_form(true);           // redundant
    CHECK(size_of() == short_size);

    packet.short_form(false);
    CHECK(size_of() == long_size);
}
