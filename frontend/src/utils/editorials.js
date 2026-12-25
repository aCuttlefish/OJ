import { ref } from 'vue'

const CUSTOM_EDITORIALS_KEY = 'oj_custom_editorials_v1'

export const hot100EditorialsRef = ref([])
let hot100EdPromise = null

export async function ensureHot100EditorialsLoaded() {
  if (hot100EditorialsRef.value.length > 0) return hot100EditorialsRef.value
  if (hot100EdPromise) return hot100EdPromise
  hot100EdPromise = (async () => {
    try {
      const resp = await fetch('/data/hot100-editorials.json')
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const data = await resp.json()
      if (Array.isArray(data)) {
        hot100EditorialsRef.value = data
      }
    } catch {
      hot100EdPromise = null
    }
    return hot100EditorialsRef.value
  })()
  return hot100EdPromise
}

export const OFFICIAL_EDITORIALS = [
  {
    id: 1,
    keywords: ['a + b problem', 'a+b'],
    complexity: { time: 'O(1)', space: 'O(1)' },
    approach: `### 思路分析
直接读入两个整数 \`A\` 和 \`B\`，输出它们的和 \`A + B\`。

### 常见易错点
- 题目范围达到 \`-10^12 <= A, B <= 10^12\`，**C++ 必须使用 \`long long\`**（32 位 \`int\` 最大只到 \`2.1 × 10^9\`，会溢出导致 WA）。
- Python 整数原生支持大数，无需担心溢出。`,
    code: {
      cpp: `#include <bits/stdc++.h>
using namespace std;

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);

    long long a, b;
    if (cin >> a >> b) {
        cout << a + b << '\\n';
    }
    return 0;
}
`,
      python: `import sys


def solve():
    data = sys.stdin.read().split()
    if len(data) < 2:
        return
    a, b = int(data[0]), int(data[1])
    print(a + b)


if __name__ == "__main__":
    solve()
`,
    },
  },
  {
    id: 2,
    keywords: ['two sum', '两数之和'],
    complexity: { time: 'O(N)', space: 'O(N)' },
    approach: `### 思路分析
遍历数组时用**哈希表**记录已经见过的数值及其下标 \`value -> index\`。

对于当前元素 \`x = nums[i]\`，先查哈希表中是否存在 \`need = target - x\`：
- 如果存在，直接输出 \`mp[need]\` 和 \`i\`（因为 \`mp[need] < i\`，天然满足从小到大顺序）。
- 否则把 \`mp[x] = i\` 存入哈希表，避免同一个元素被使用两次。

### 对比
- 暴力双层循环需要 \`O(N^2)\`，哈希表一次遍历即可做到 \`O(N)\`。`,
    code: {
      cpp: `#include <bits/stdc++.h>
using namespace std;

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);

    int n;
    long long target;
    if (!(cin >> n >> target)) return 0;

    unordered_map<long long, int> mp;
    mp.reserve(n * 2);
    for (int i = 0; i < n; ++i) {
        long long x;
        cin >> x;
        long long need = target - x;
        auto it = mp.find(need);
        if (it != mp.end()) {
            cout << it->second << ' ' << i << '\\n';
            return 0;
        }
        mp[x] = i;
    }
    return 0;
}
`,
      python: `import sys


def solve():
    data = sys.stdin.read().split()
    if not data:
        return
    n = int(data[0])
    target = int(data[1])
    nums = list(map(int, data[2:2 + n]))
    seen = {}
    for i, x in enumerate(nums):
        need = target - x
        if need in seen:
            print(f"{seen[need]} {i}")
            return
        seen[x] = i


if __name__ == "__main__":
    solve()
`,
    },
  },
  {
    id: 3,
    keywords: ['valid parentheses', '有效括号'],
    complexity: { time: 'O(|s|)', space: 'O(|s|)' },
    approach: `### 思路分析
经典的**栈（Stack）**匹配问题。从左到右扫描字符串 \`s\`：
- 遇到左括号 \`(\`、\`[\`、\`{\` 时入栈；
- 遇到右括号时，检查栈是否非空且栈顶是对应的左括号，若不匹配直接输出 \`false\`；匹配则弹出栈顶。
- 遍历结束后，若栈为空则输出 \`true\`，否则仍有未闭合的左括号，输出 \`false\`。

### 常见易错点
- 别忘了处理单个右括号（例如 \`"]"\`，栈为空时直接判假）和单个左括号（例如 \`"("\`，循环结束时栈非空）。`,
    code: {
      cpp: `#include <bits/stdc++.h>
using namespace std;

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);

    string s;
    if (!(cin >> s)) {
        cout << "true\\n";
        return 0;
    }

    stack<char> st;
    for (char c : s) {
        if (c == '(' || c == '[' || c == '{') {
            st.push(c);
        } else {
            if (st.empty()) {
                cout << "false\\n";
                return 0;
            }
            char top = st.top();
            st.pop();
            if ((c == ')' && top != '(') ||
                (c == ']' && top != '[') ||
                (c == '}' && top != '{')) {
                cout << "false\\n";
                return 0;
            }
        }
    }
    cout << (st.empty() ? "true" : "false") << '\\n';
    return 0;
}
`,
      python: `import sys


def solve():
    s = sys.stdin.read().strip()
    pairs = {')': '(', ']': '[', '}': '{'}
    stack = []
    for ch in s:
        if ch in pairs.values():
            stack.append(ch)
        elif ch in pairs:
            if not stack or stack.pop() != pairs[ch]:
                print("false")
                return
    print("true" if not stack else "false")


if __name__ == "__main__":
    solve()
`,
    },
  },
  {
    id: 4,
    keywords: ['longest increasing subsequence', '最长严格递增子序列', 'lis'],
    complexity: { time: 'O(N log N)', space: 'O(N)' },
    approach: `### 思路分析
维护数组 \`tails\`，其中 \`tails[k]\` 表示长度为 \`k + 1\` 的所有严格递增子序列中**末尾元素的最小值**。

由于 \`tails\` 保持严格递增，对每个新数 \`x\`：
- 使用二分查找（\`lower_bound\` / \`bisect_left\`）找到第一个 **\`>= x\`** 的位置 \`pos\`；
- 如果 \`pos == len(tails)\`，说明 \`x\` 可以接在目前最长子序列后面，追加到末尾；
- 否则用 \`x\` 替换 \`tails[pos]\`，让同等长度的子序列拥有更小的末尾，给后续留出更大空间。

最后 \`len(tails)\` 就是最长严格递增子序列的长度。

### 常见易错点
- 题目要求**严格递增**，因此必须用 \`lower_bound\`（找 \`>=\`）而不是 \`upper_bound\`（找 \`>\`），否则相等元素会被重复计入。`,
    code: {
      cpp: `#include <bits/stdc++.h>
using namespace std;

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);

    int n;
    if (!(cin >> n)) return 0;

    vector<long long> tails;
    for (int i = 0; i < n; ++i) {
        long long x;
        cin >> x;
        auto it = lower_bound(tails.begin(), tails.end(), x);
        if (it == tails.end()) {
            tails.push_back(x);
        } else {
            *it = x;
        }
    }
    cout << tails.size() << '\\n';
    return 0;
}
`,
      python: `import sys
from bisect import bisect_left


def solve():
    data = sys.stdin.read().split()
    if not data:
        return
    n = int(data[0])
    nums = list(map(int, data[1:1 + n]))
    tails = []
    for x in nums:
        idx = bisect_left(tails, x)
        if idx == len(tails):
            tails.append(x)
        else:
            tails[idx] = x
    print(len(tails))


if __name__ == "__main__":
    solve()
`,
    },
  },
  {
    id: 5,
    keywords: ['count primes', '区间质数统计'],
    complexity: { time: 'O(N log log N)', space: 'O(N)' },
    approach: `### 思路分析
朴素试除法复杂度为 \`O(N^2)\`，在 \`N = 200000\` 时必然触发 **TLE**。改用**埃拉托斯特尼筛法（Sieve of Eratosthenes）**：

1. 初始化布尔数组 \`is_prime[0..N-1]\` 为 \`true\`，标记 \`0\` 和 \`1\` 为 \`false\`。
2. 只需枚举 \`p\` 从 \`2\` 到 \`sqrt(N)\`：如果 \`is_prime[p]\` 为真，就从 \`p * p\` 开始以步长 \`p\` 把所有倍数划掉。
3. 最后统计 \`is_prime\` 中 \`true\` 的个数。

### 边界注意
- 题目要求统计**严格小于 \`N\`** 的质数数量，当 \`N <= 2\` 时答案为 \`0\`。
- Python 中可用切片赋值 \`is_prime[p*p:n:p] = [False] * ...\` 大幅提速。`,
    code: {
      cpp: `#include <bits/stdc++.h>
using namespace std;

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);

    int n;
    if (!(cin >> n)) return 0;
    if (n <= 2) {
        cout << 0 << '\\n';
        return 0;
    }

    vector<uint8_t> isPrime(n, 1);
    isPrime[0] = isPrime[1] = 0;
    for (int p = 2; 1LL * p * p < n; ++p) {
        if (isPrime[p]) {
            for (int m = p * p; m < n; m += p) {
                isPrime[m] = 0;
            }
        }
    }

    int cnt = 0;
    for (int i = 2; i < n; ++i) cnt += isPrime[i];
    cout << cnt << '\\n';
    return 0;
}
`,
      python: `import sys


def solve():
    data = sys.stdin.read().split()
    if not data:
        return
    n = int(data[0])
    if n <= 2:
        print(0)
        return
    sieve = bytearray([1]) * n
    sieve[0] = sieve[1] = 0
    limit = int(n ** 0.5) + 1
    for p in range(2, limit):
        if sieve[p]:
            sieve[p * p:n:p] = bytearray(((n - 1 - p * p) // p) + 1)
    print(sum(sieve))


if __name__ == "__main__":
    solve()
`,
    },
  },
  {
    id: 6,
    keywords: ['palindrome number', '回文数判断'],
    complexity: { time: 'O(log10 x)', space: 'O(1)' },
    approach: `### 思路分析
负数一定不是回文数；末尾为 \`0\` 且本身不为 \`0\` 的正整数也不是回文数。

只需**反转整数的后半部分**即可避免整数溢出：
- 不断执行 \`rev = rev * 10 + x % 10; x /= 10;\`，直到 \`x <= rev\`。
- 若位数为偶数，判断 \`x == rev\`；若位数为奇数，判断 \`x == rev / 10\`。

（在 Python 中直接比较 \`s == s[::-1]\` 也很简洁。）`,
    code: {
      cpp: `#include <bits/stdc++.h>
using namespace std;

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);

    long long x;
    if (!(cin >> x)) return 0;
    if (x < 0 || (x % 10 == 0 && x != 0)) {
        cout << "false\\n";
        return 0;
    }

    long long rev = 0;
    while (x > rev) {
        rev = rev * 10 + x % 10;
        x /= 10;
    }
    cout << (x == rev || x == rev / 10 ? "true" : "false") << '\\n';
    return 0;
}
`,
      python: `import sys


def solve():
    data = sys.stdin.read().split()
    if not data:
        return
    x = int(data[0])
    if x < 0:
        print("false")
        return
    s = str(x)
    print("true" if s == s[::-1] else "false")


if __name__ == "__main__":
    solve()
`,
    },
  },
  {
    id: 7,
    keywords: ['binary search', '有序数组二分查找', '二分查找'],
    complexity: { time: 'O(log N)', space: 'O(1)' },
    approach: `### 思路分析
经典闭区间 \`[lo, hi]\` 二分查找：
- 初始 \`lo = 0, hi = N - 1\`，循环条件 \`lo <= hi\`；
- 取中点 \`mid = lo + (hi - lo) / 2\`（避免 \`lo + hi\` 溢出）；
- 若 \`nums[mid] == target\` 直接返回 \`mid\`；小于目标则 \`lo = mid + 1\`，大于目标则 \`hi = mid - 1\`。
- 循环结束仍未找到，返回 \`-1\`。`,
    code: {
      cpp: `#include <bits/stdc++.h>
using namespace std;

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);

    int n;
    long long target;
    if (!(cin >> n >> target)) return 0;
    vector<long long> a(n);
    for (int i = 0; i < n; ++i) cin >> a[i];

    int lo = 0, hi = n - 1;
    while (lo <= hi) {
        int mid = lo + (hi - lo) / 2;
        if (a[mid] == target) {
            cout << mid << '\\n';
            return 0;
        } else if (a[mid] < target) {
            lo = mid + 1;
        } else {
            hi = mid - 1;
        }
    }
    cout << -1 << '\\n';
    return 0;
}
`,
      python: `import sys


def solve():
    data = sys.stdin.read().split()
    if not data:
        return
    n = int(data[0])
    target = int(data[1])
    nums = list(map(int, data[2:2 + n]))
    lo, hi = 0, n - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        if nums[mid] == target:
            print(mid)
            return
        if nums[mid] < target:
            lo = mid + 1
        else:
            hi = mid - 1
    print(-1)


if __name__ == "__main__":
    solve()
`,
    },
  },
  {
    id: 8,
    keywords: ['maximum subarray', '最大子数组和'],
    complexity: { time: 'O(N)', space: 'O(1)' },
    approach: `### 思路分析
使用 **Kadane 算法（动态规划空间压缩）**：
- 设 \`cur\` 表示以当前位置结尾的最大连续子数组和；
- 状态转移：\`cur = max(nums[i], cur + nums[i])\`，即“要么从当前元素重新开始，要么接在前一段后面”；
- 同步维护全局最大值 \`best = max(best, cur)\`。

### 常见易错点
- **不要把 \`best\` 初始化为 \`0\`**，当数组全为负数时（如 \`[-5, -2, -9]\`），正确答案是 \`-2\`；应初始化为 \`nums[0]\`。`,
    code: {
      cpp: `#include <bits/stdc++.h>
using namespace std;

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);

    int n;
    if (!(cin >> n) || n <= 0) return 0;

    long long x;
    cin >> x;
    long long cur = x, best = x;
    for (int i = 1; i < n; ++i) {
        cin >> x;
        cur = max(x, cur + x);
        best = max(best, cur);
    }
    cout << best << '\\n';
    return 0;
}
`,
      python: `import sys


def solve():
    data = sys.stdin.read().split()
    if not data:
        return
    n = int(data[0])
    nums = list(map(int, data[1:1 + n]))
    cur = best = nums[0]
    for x in nums[1:]:
        cur = max(x, cur + x)
        best = max(best, cur)
    print(best)


if __name__ == "__main__":
    solve()
`,
    },
  },
  {
    id: 9,
    keywords: ['merge intervals', '合并重叠区间'],
    complexity: { time: 'O(N log N)', space: 'O(N)' },
    approach: `### 思路分析
将所有区间按**左端点 \`l\` 升序排序**，然后顺序扫描维护结果数组 \`res\`：
- 如果 \`res\` 为空，或当前区间左端点 \`l > res.back().r\`（与上一段不相交），直接追加 \`[l, r]\`；
- 否则说明重叠或端点相接，更新 \`res.back().r = max(res.back().r, r)\`。

最后按行输出合并后的所有区间。`,
    code: {
      cpp: `#include <bits/stdc++.h>
using namespace std;

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);

    int n;
    if (!(cin >> n) || n <= 0) return 0;
    vector<pair<long long, long long>> ivs(n);
    for (int i = 0; i < n; ++i) cin >> ivs[i].first >> ivs[i].second;

    sort(ivs.begin(), ivs.end());
    vector<pair<long long, long long>> res;
    for (auto [l, r] : ivs) {
        if (res.empty() || l > res.back().second) {
            res.push_back({l, r});
        } else {
            res.back().second = max(res.back().second, r);
        }
    }

    for (auto [l, r] : res) {
        cout << l << ' ' << r << '\\n';
    }
    return 0;
}
`,
      python: `import sys


def solve():
    data = sys.stdin.read().split()
    if not data:
        return
    n = int(data[0])
    ivs = sorted(
        (int(data[1 + 2 * i]), int(data[2 + 2 * i]))
        for i in range(n)
    )
    res = [list(ivs[0])]
    for l, r in ivs[1:]:
        if l <= res[-1][1]:
            res[-1][1] = max(res[-1][1], r)
        else:
            res.append([l, r])
    for l, r in res:
        print(f"{l} {r}")


if __name__ == "__main__":
    solve()
`,
    },
  },
  {
    id: 10,
    keywords: ['0-1 knapsack', '0-1 背包', '背包问题'],
    complexity: { time: 'O(N · W)', space: 'O(W)' },
    approach: `### 思路分析
经典一维滚动数组 **0-1 背包 DP**：
- 设 \`dp[j]\` 表示容量不超过 \`j\` 时能取得的最大总价值；
- 对于每件物品 \`(w, v)\`，**从大到小倒序枚举容量** \`j = W .. w\`：
  \`dp[j] = max(dp[j], dp[j - w] + v)\`。

### 关键细节
- **为什么必须倒序枚举？** 倒序保证转移时使用的 \`dp[j - w]\` 仍是上一轮（未放当前物品）的状态，防止同一件物品被重复选取变成完全背包。`,
    code: {
      cpp: `#include <bits/stdc++.h>
using namespace std;

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);

    int n, W;
    if (!(cin >> n >> W)) return 0;

    vector<long long> dp(W + 1, 0);
    for (int i = 0; i < n; ++i) {
        int w;
        long long v;
        cin >> w >> v;
        for (int j = W; j >= w; --j) {
            dp[j] = max(dp[j], dp[j - w] + v);
        }
    }
    cout << dp[W] << '\\n';
    return 0;
}
`,
      python: `import sys


def solve():
    data = sys.stdin.read().split()
    if not data:
        return
    n, W = int(data[0]), int(data[1])
    dp = [0] * (W + 1)
    for i in range(n):
        w = int(data[2 + 2 * i])
        v = int(data[3 + 2 * i])
        for j in range(W, w - 1, -1):
            cand = dp[j - w] + v
            if cand > dp[j]:
                dp[j] = cand
    print(dp[W])


if __name__ == "__main__":
    solve()
`,
    },
  },
  {
    id: 11,
    keywords: ['shortest path in grid', '网格最短路径'],
    complexity: { time: 'O(R · C)', space: 'O(R · C)' },
    approach: `### 思路分析
所有边权均为 1 的无权图最短路问题，直接用**广度优先搜索（BFS）**：
- 若起点 \`(0, 0)\` 或终点 \`(R-1, C-1)\` 是障碍物 \`1\`，直接输出 \`-1\`；
- 将 \`(0, 0)\` 入队并标记距离 \`dist[0][0] = 0\`；
- 每次弹出队头，向上下左右 4 个方向扩展未访问且为 \`0\` 的格子；首次到达终点时的步数即为最短路径长度。`,
    code: {
      cpp: `#include <bits/stdc++.h>
using namespace std;

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);

    int R, C;
    if (!(cin >> R >> C)) return 0;
    vector<vector<int>> g(R, vector<int>(C));
    for (int r = 0; r < R; ++r) {
        for (int c = 0; c < C; ++c) {
            cin >> g[r][c];
        }
    }
    if (g[0][0] == 1 || g[R - 1][C - 1] == 1) {
        cout << -1 << '\\n';
        return 0;
    }

    vector<vector<int>> dist(R, vector<int>(C, -1));
    queue<pair<int, int>> q;
    dist[0][0] = 0;
    q.push({0, 0});
    const int dr[4] = {1, -1, 0, 0};
    const int dc[4] = {0, 0, 1, -1};

    while (!q.empty()) {
        auto [r, c] = q.front();
        q.pop();
        if (r == R - 1 && c == C - 1) {
            cout << dist[r][c] << '\\n';
            return 0;
        }
        for (int k = 0; k < 4; ++k) {
            int nr = r + dr[k], nc = c + dc[k];
            if (nr >= 0 && nr < R && nc >= 0 && nc < C && g[nr][nc] == 0 && dist[nr][nc] == -1) {
                dist[nr][nc] = dist[r][c] + 1;
                q.push({nr, nc});
            }
        }
    }
    cout << -1 << '\\n';
    return 0;
}
`,
      python: `import sys
from collections import deque


def solve():
    data = sys.stdin.read().split()
    if not data:
        return
    R, C = int(data[0]), int(data[1])
    grid = [list(map(int, data[2 + r * C:2 + (r + 1) * C])) for r in range(R)]
    if grid[0][0] == 1 or grid[R - 1][C - 1] == 1:
        print(-1)
        return
    dist = [[-1] * C for _ in range(R)]
    dist[0][0] = 0
    q = deque([(0, 0)])
    while q:
        r, c = q.popleft()
        if r == R - 1 and c == C - 1:
            print(dist[r][c])
            return
        for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nr, nc = r + dr, c + dc
            if 0 <= nr < R and 0 <= nc < C and grid[nr][nc] == 0 and dist[nr][nc] == -1:
                dist[nr][nc] = dist[r][c] + 1
                q.append((nr, nc))
    print(-1)


if __name__ == "__main__":
    solve()
`,
    },
  },
  {
    id: 12,
    keywords: ['edit distance', '编辑距离'],
    complexity: { time: 'O(|a| · |b|)', space: 'O(min(|a|, |b|))' },
    approach: `### 思路分析
经典二维动态规划（Levenshtein 编辑距离）：
- 设 \`dp[i][j]\` 表示把 \`a[0..i-1]\` 变为 \`b[0..j-1]\` 的最少操作数。
- 边界：\`dp[i][0] = i\`（全删），\`dp[0][j] = j\`（全插）。
- 转移：
  - 若 \`a[i-1] == b[j-1]\`：\`dp[i][j] = dp[i-1][j-1]\`；
  - 否则取三种操作的最小值加 1：\`1 + min(dp[i-1][j-1], dp[i-1][j], dp[i][j-1])\`（替换 / 删除 / 插入）。

滚动成一维数组即可把空间优化到 \`O(|b|)\`。`,
    code: {
      cpp: `#include <bits/stdc++.h>
using namespace std;

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);

    string a, b;
    if (!(cin >> a >> b)) return 0;
    int m = (int)a.size(), n = (int)b.size();

    vector<int> dp(n + 1);
    for (int j = 0; j <= n; ++j) dp[j] = j;

    for (int i = 1; i <= m; ++i) {
        int prev = dp[0];
        dp[0] = i;
        for (int j = 1; j <= n; ++j) {
            int cur = dp[j];
            if (a[i - 1] == b[j - 1]) {
                dp[j] = prev;
            } else {
                dp[j] = 1 + min({prev, dp[j], dp[j - 1]});
            }
            prev = cur;
        }
    }
    cout << dp[n] << '\\n';
    return 0;
}
`,
      python: `import sys


def solve():
    lines = sys.stdin.read().splitlines()
    if len(lines) < 2:
        return
    a, b = lines[0].strip(), lines[1].strip()
    m, n = len(a), len(b)
    dp = list(range(n + 1))
    for i in range(1, m + 1):
        prev = dp[0]
        dp[0] = i
        for j in range(1, n + 1):
            cur = dp[j]
            if a[i - 1] == b[j - 1]:
                dp[j] = prev
            else:
                dp[j] = 1 + min(prev, dp[j], dp[j - 1])
            prev = cur
    print(dp[n])


if __name__ == "__main__":
    solve()
`,
    },
  },
]

function readCustomMap() {
  if (typeof localStorage === 'undefined') return {}
  try {
    const raw = localStorage.getItem(CUSTOM_EDITORIALS_KEY)
    return raw ? JSON.parse(raw) : {}
  } catch {
    return {}
  }
}

function writeCustomMap(map) {
  if (typeof localStorage === 'undefined') return
  try {
    localStorage.setItem(CUSTOM_EDITORIALS_KEY, JSON.stringify(map))
  } catch {
    // ignore storage errors
  }
}

export function findOfficialEditorial(problem) {
  if (!problem) return null
  const pool = [...OFFICIAL_EDITORIALS, ...hot100EditorialsRef.value]
  const titleLower = String(problem.title || '').toLowerCase()

  // Sort by longest keyword match first so "环形链表 ii" beats "环形链表"
  let bestKwMatch = null
  let bestKwLen = 0
  for (const e of pool) {
    for (const kw of e.keywords || []) {
      const k = String(kw || '').toLowerCase()
      if (k && titleLower.includes(k) && k.length > bestKwLen) {
        bestKwLen = k.length
        bestKwMatch = e
      }
    }
  }
  if (bestKwMatch) return bestKwMatch

  const pid = Number(problem.id)
  return pool.find((e) => Number(e.id) === pid) || null
}

export function getEditorial(problem) {
  if (!problem) return null
  const customMap = readCustomMap()
  const custom = customMap[String(problem.id)]
  const official = findOfficialEditorial(problem)
  if (custom) {
    return {
      source: 'custom',
      hasOfficial: Boolean(official),
      complexity: custom.complexity || { time: '', space: '' },
      approach: custom.approach || '',
      code: {
        cpp: custom.code?.cpp || '',
        python: custom.code?.python || '',
      },
      updatedAt: custom.updatedAt || '',
    }
  }
  if (official) {
    return {
      source: 'official',
      hasOfficial: true,
      complexity: official.complexity,
      approach: official.approach,
      code: { ...official.code },
    }
  }
  return null
}

export function saveCustomEditorial(problemId, data) {
  const map = readCustomMap()
  map[String(problemId)] = {
    complexity: {
      time: String(data?.complexity?.time || '').trim(),
      space: String(data?.complexity?.space || '').trim(),
    },
    approach: String(data?.approach || ''),
    code: {
      cpp: String(data?.code?.cpp || ''),
      python: String(data?.code?.python || ''),
    },
    updatedAt: new Date().toISOString(),
  }
  writeCustomMap(map)
}

export function deleteCustomEditorial(problemId) {
  const map = readCustomMap()
  delete map[String(problemId)]
  writeCustomMap(map)
}
