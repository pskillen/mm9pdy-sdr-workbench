"""Air bits only. NXDN TS 1-A §§4–6 and M17 §2. No Workbench imports."""

import numpy as np


def bits(x, n):
    return [int(b) for b in f"{x:0{n}b}"]


def dibits(b):
    return np.array(b).reshape(-1, 2) @ [2, 1]


def crc(b, n, poly):
    # Polynomial division of augmented data with all-ones initial register.
    v = int("".join(map(str, b)), 2) << n
    v ^= ((1 << n) - 1) << len(b)
    while v.bit_length() > n:
        v ^= ((1 << n) | poly) << (v.bit_length() - n - 1)
    return bits(v, n)


def conv(b, mask):
    c = np.array([np.convolve(b, g) % 2 for g in ([1, 0, 0, 1, 1], [1, 1, 1, 0, 1])]).T.ravel()
    return c[np.resize(np.array(mask, bool), len(c))]


def block(b, n):
    sac = n == 6
    c = conv(b + crc(b, n, 0x27 if sac else 0x80F), [1] * 5 + [0] if sac else [1, 0, 1, 1])
    return c.reshape(5 if sac else 9, -1).T.ravel().tolist()


def nxdn(rate, rng, probe=""):
    # NXDN96 EHR alternates voice and two FACCH1s. LICH includes parity.
    pn = bits(0xE4, 9)[::-1]
    for i in range(173):
        pn.append(pn[i] ^ pn[i + 4])
    msg = bits(1, 8) + bits(0, 8) + bits(34 if rate == 96 else 32, 8) + bits(1234, 16) + bits(100, 16) + [0] * 24
    replay = probe.startswith("pattern")
    body = 119 if replay else (28 if rate == 96 else 16)
    labels = ["H"] * (3 if replay else 1) + ["C" if rate == 96 and i % 2 else "V" for i in range(body)] + ["R"]
    out = []
    for i, label in enumerate(labels):
        k = (i - (3 if replay else 1)) % 4
        field = msg[18 * k : 18 * k + 18] if label in "VC" else bits(0x10, 8) + [0] * 10
        sa = block(bits(3 - k if label in "VC" else 0, 2) + bits(1, 6) + field, 6)
        lich = {"V": 0xAC, "C": 0xA0}.get(label, 0x81)
        payload = block(msg if label != "R" else bits(8, 8) + msg[8:], 12) * 2
        if label == "V":
            payload = rng.integers(0, 2, 288).tolist()
        if replay and label == "C":
            # Reproduce only the *differences* seen in the archived over.
            if i % 8 in (4, 6) and probe != "pattern-fac":
                sa = [0] * 60
            if probe != "pattern-sac":
                for j in [0, 2, 5, 6] if i % 8 == 0 else [1, 2, 3, 5, 6]:
                    payload[j] ^= 1
        if probe == "sa1":
            sa[7] ^= 1
        if probe == "voice1" and label == "V":
            payload[0] ^= 1
        if probe == "drop" and i == 5:
            sa[:] = [0] * 60
        b = [z for x in bits(lich, 8) for z in (x, 1)] + sa + payload
        out.append(np.r_[dibits(bits(0xCDF59, 20)), dibits(b) ^ (2 * np.array(pn))])
    return out, 2 * (len(labels) - labels.count("V"))


def m17(rng):
    # Data stream with link setup and six rotating Golay-coded LICH chunks.
    whitening = np.unpackbits(
        np.frombuffer(
            bytes.fromhex(
                "d6b5e23082ff8462ba4e9690d898dd5d0cc85243911df86e682f35da14eacd76198dd580d133871357182d2978c3"
            ),
            "u1",
        )
    )
    golay = [0x8EB, 0x93E, 0xA97, 0xDC6, 0x367, 0x6CD, 0xD99, 0x3DA, 0x7B4, 0xF68, 0x63B, 0xC75]

    def air(sync, b):
        j = np.arange(368)
        return dibits(bits(sync, 16) + (b[(45 * j + 92 * j * j) % 368] ^ whitening).tolist())

    lsf = [1] * 48 + bits(12345, 48) + bits(3, 16) + [0] * 112
    lsf += crc(lsf, 16, 0x5935)
    out = [air(0x55F7, conv(lsf, [1, 1, 0, 1] * 15 + [1]))]
    for i in range(18):
        k = i % 6
        lich = []
        for word in np.array(lsf[k * 40 : k * 40 + 40] + bits(k << 5, 8)).reshape(4, 12):
            p = 0
            for b, row in zip(word[::-1], golay):
                if b:
                    p ^= row
            lich += word.tolist() + bits(p, 12)
        data = bits(i + (32768 if i == 17 else 0), 16) + rng.integers(0, 2, 128).tolist()
        out.append(air(0xFF5D, np.r_[lich, conv(data, [1] * 11 + [0])]))
    return out
