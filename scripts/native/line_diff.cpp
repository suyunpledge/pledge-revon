// Line matching for unified diffs. Match CPython SequenceMatcher with isjunk=None and autojunk=True.
#include <algorithm>
#include <cstdint>
#include <vector>

namespace {
struct Block { int a, b, size; };
struct Range { int a0, a1, b0, b1; };

Block longest(const uint32_t* a, const uint32_t* b, const Range r,
              const std::vector<std::vector<int>>& positions) {
    Block best{r.a0, r.b0, 0};
    // For each B column keep only the previous A row's diagonal run.
    std::vector<int> length(r.b1 - r.b0 + 1);
    std::vector<int> row(length.size(), -2);
    for (int i = r.a0; i < r.a1; ++i) {
        const auto& hits = positions[a[i]];
        auto first = std::lower_bound(hits.begin(), hits.end(), r.b0);
        auto end = std::lower_bound(first, hits.end(), r.b1);
        while (end != first) {
            const int j = *--end;
            const int slot = j - r.b0 + 1;
            const int k = 1 + (row[slot-1] == i-1 ? length[slot-1] : 0);
            row[slot] = i;
            length[slot] = k;
            // Descending columns preserve the diagonal. Break ties by earliest A, then B.
            if (k > best.size || (k == best.size && i-k+1 == best.a && j-k+1 < best.b))
                best = {i-k+1, j-k+1, k};
        }
    }
    // Popular lines may extend a seed, even when the only seed is the empty prefix.
    while (best.a > r.a0 && best.b > r.b0 && a[best.a-1] == b[best.b-1]) {
        --best.a; --best.b; ++best.size;
    }
    while (best.a+best.size < r.a1 && best.b+best.size < r.b1 &&
           a[best.a+best.size] == b[best.b+best.size])
        ++best.size;
    return best;
}
}

extern "C" __declspec(dllexport) int revon_line_blocks_v1(
    const uint32_t* a, int na, const uint32_t* b, int nb, int classes, int32_t* out, int capacity) noexcept {
    if (!a || !b || !out || na < 1 || nb < 1 || na > 131072 || nb > 131072 ||
        classes < 1 || classes > na+nb || capacity < std::min(na, nb)) return -1;
    try {
        std::vector<std::vector<int>> positions(classes);
        for (int i = 0; i < na; ++i) if (a[i] >= static_cast<uint32_t>(classes)) return -1;
        for (int j = 0; j < nb; ++j) {
            if (b[j] >= static_cast<uint32_t>(classes)) return -1;
            positions[b[j]].push_back(j);
        }
        if (nb >= 200) {
            for (auto& hits : positions)
                if (hits.size() > static_cast<size_t>(nb/100+1)) hits.clear();
        }
        std::vector<Range> pending{{0, na, 0, nb}};
        std::vector<Block> blocks;
        while (!pending.empty()) {
            const Range r = pending.back();
            pending.pop_back();
            const Block m = longest(a, b, r, positions);
            if (!m.size) continue;
            blocks.push_back(m);
            if (r.a0 < m.a && r.b0 < m.b) pending.push_back({r.a0, m.a, r.b0, m.b});
            if (m.a+m.size < r.a1 && m.b+m.size < r.b1)
                pending.push_back({m.a+m.size, r.a1, m.b+m.size, r.b1});
        }
        std::sort(blocks.begin(), blocks.end(), [](Block x, Block y) { return x.a < y.a; });
        int count = 0;
        for (Block m : blocks) {
            if (count) {
                int32_t* prev = out + 3*(count-1);
                if (prev[0]+prev[2] == m.a && prev[1]+prev[2] == m.b) {
                    prev[2] += m.size;
                    continue;
                }
            }
            out[3*count] = m.a; out[3*count+1] = m.b; out[3*count+2] = m.size;
            ++count;
        }
        return count;
    } catch (...) {
        return -1;
    }
}
