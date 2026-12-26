-- ============================================================================
-- OJ Microservices + AI Debug Agent (OpenGauss 5.0 初始化建表与种子数据)
-- 维护人: 彭启诚
-- 说明:
--   1. 在 OpenGauss 容器初始化阶段自动执行，或在目标库 oj_db 下手动执行。
--   2. JSON 字段统一使用 TEXT 存储，确保各语言驱动兼容。
--   3. OpenGauss 5.0 不支持 PostgreSQL 9.5+ 的 ON CONFLICT 语法，必须使用
--      原生 ON DUPLICATE KEY UPDATE NOTHING。
--   4. OpenGauss 5.0 默认兼容模式为 Oracle ('A')，会把空串 '' 转为 NULL，
--      因此必须开启 behavior_compat_options = 'accept_empty_str'。
-- ============================================================================

SET behavior_compat_options = 'accept_empty_str';

CREATE TABLE IF NOT EXISTS users (
    id BIGSERIAL PRIMARY KEY,
    username VARCHAR(64) UNIQUE NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    role VARCHAR(16) NOT NULL DEFAULT 'user',
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS problems (
    id BIGSERIAL PRIMARY KEY,
    title VARCHAR(128) NOT NULL,
    difficulty VARCHAR(16) NOT NULL,
    description TEXT NOT NULL,
    input_desc TEXT NOT NULL,
    output_desc TEXT NOT NULL,
    sample_cases_json TEXT NOT NULL,
    test_cases_json TEXT NOT NULL,
    time_limit_ms INT NOT NULL DEFAULT 2000,
    memory_limit_mb INT NOT NULL DEFAULT 256,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS submissions (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id),
    problem_id BIGINT NOT NULL REFERENCES problems(id),
    language VARCHAR(16) NOT NULL,
    code TEXT NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'PENDING',
    time_ms INT NOT NULL DEFAULT 0,
    memory_kb INT NOT NULL DEFAULT 0,
    passed_cases INT NOT NULL DEFAULT 0,
    total_cases INT NOT NULL DEFAULT 0,
    error_output TEXT NOT NULL DEFAULT '',
    failed_case_json TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_problems_difficulty_id ON problems(difficulty, id);
CREATE INDEX IF NOT EXISTS idx_submissions_user ON submissions(user_id);
CREATE INDEX IF NOT EXISTS idx_submissions_problem ON submissions(problem_id);
CREATE INDEX IF NOT EXISTS idx_submissions_status ON submissions(status);

-- ============================================================================
-- 预置演示账号占位行
-- 说明:
--   password_hash 为哨兵值 '__SEED_ON_BOOT__'，避免手写虚假 bcrypt 哈希导致登录失败。
--   gateway-auth 服务首次启动时会自动将 '__SEED_ON_BOOT__' 替换为标准 bcrypt($2a$10$) 哈希：
--     admin    -> Admin@2026
--     student1 -> Student@2026
--   同时固定 id=1 / id=2，保证测试与外键引用稳定。
-- ============================================================================
INSERT INTO users (id, username, password_hash, role)
VALUES
    (1, 'admin', '__SEED_ON_BOOT__', 'admin'),
    (2, 'student1', '__SEED_ON_BOOT__', 'user')
ON DUPLICATE KEY UPDATE NOTHING;

SELECT setval('users_id_seq', COALESCE((SELECT MAX(id) FROM users), 1), true);

-- ============================================================================
-- 预置 106 道算法题（#1~#12 基础与经典题 + #13~#106 补齐完整 LeetCode Hot 100）
-- ============================================================================
INSERT INTO problems (id, title, difficulty, description, input_desc, output_desc, sample_cases_json, test_cases_json, time_limit_ms, memory_limit_mb)
VALUES
(
    1,
    'A + B Problem',
    'Easy',
    '给定两个整数 A 和 B，计算并输出它们的和 A + B。',
    '一行包含两个以空格分隔的整数 A 和 B（-10^12 <= A, B <= 10^12）。',
    '输出一个整数，表示 A + B 的结果。',
    '[{"input":"1 2\n","output":"3\n"},{"input":"-5 10\n","output":"5\n"}]',
    '[{"input":"1 2\n","output":"3\n"},{"input":"-5 10\n","output":"5\n"},{"input":"0 0\n","output":"0\n"},{"input":"1000000000000 1000000000000\n","output":"2000000000000\n"},{"input":"-999999 999999\n","output":"0\n"}]',
    2000,
    256
),
(
    2,
    'Two Sum（两数之和）',
    'Easy',
    '给定一个长度为 N 的整数数组 nums 和一个目标整数 target，请找出数组中和为 target 的两个元素的下标（0-based，保证答案唯一），按从小到大顺序输出这两个下标。',
    '第一行输入两个整数 N 和 target（2 <= N <= 10000）。第二行输入 N 个以空格分隔的整数。',
    '输出两个整数 i 和 j（i < j），以空格分隔。',
    '[{"input":"4 9\n2 7 11 15\n","output":"0 1\n"},{"input":"3 6\n3 2 4\n","output":"1 2\n"}]',
    '[{"input":"4 9\n2 7 11 15\n","output":"0 1\n"},{"input":"3 6\n3 2 4\n","output":"1 2\n"},{"input":"2 6\n3 3\n","output":"0 1\n"},{"input":"5 -8\n-1 -2 -3 -4 -5\n","output":"2 4\n"},{"input":"6 100\n10 20 30 40 60 95\n","output":"3 4\n"}]',
    2000,
    256
),
(
    3,
    'Valid Parentheses（有效括号）',
    'Easy',
    '给定一个只包括 ''('', '')'', ''{'', ''}'', ''['', '']'' 的字符串 s，判断字符串是否有效。左括号必须用相同类型的右括号以正确顺序闭合。',
    '一行包含一个仅由括号字符组成的字符串 s（1 <= |s| <= 10000）。',
    '如果有效输出 true，否则输出 false。',
    '[{"input":"()[]{}\n","output":"true\n"},{"input":"([)]\n","output":"false\n"}]',
    '[{"input":"()[]{}\n","output":"true\n"},{"input":"([)]\n","output":"false\n"},{"input":"{[]}\n","output":"true\n"},{"input":"(\n","output":"false\n"},{"input":"]\n","output":"false\n"},{"input":"(((())))\n","output":"true\n"}]',
    2000,
    256
),
(
    4,
    'Longest Increasing Subsequence（最长严格递增子序列）',
    'Medium',
    '给你一个整数数组 nums，找到其中最长严格递增子序列的长度。',
    '第一行输入一个整数 N（1 <= N <= 2500）。第二行输入 N 个整数。',
    '输出一个整数，表示最长严格递增子序列的长度。',
    '[{"input":"8\n10 9 2 5 3 7 101 18\n","output":"4\n"},{"input":"6\n0 1 0 3 2 3\n","output":"4\n"}]',
    '[{"input":"8\n10 9 2 5 3 7 101 18\n","output":"4\n"},{"input":"6\n0 1 0 3 2 3\n","output":"4\n"},{"input":"5\n7 7 7 7 7\n","output":"1\n"},{"input":"1\n42\n","output":"1\n"},{"input":"7\n1 3 6 7 9 4 10\n","output":"6\n"}]',
    2000,
    256
),
(
    5,
    'Count Primes（区间质数统计 — TLE 与 AI 优化演示题）',
    'Medium',
    '给定整数 N，统计所有严格小于 N 的非负质数的数量。注意：如果使用 O(N^2) 朴素试除法在大数据用例下会触发 TLE，推荐使用埃拉托斯特尼筛法。',
    '一行输入一个非负整数 N（0 <= N <= 300000）。',
    '输出一个整数，表示小于 N 的质数个数。',
    '[{"input":"10\n","output":"4\n"},{"input":"0\n","output":"0\n"}]',
    '[{"input":"10\n","output":"4\n"},{"input":"0\n","output":"0\n"},{"input":"1\n","output":"0\n"},{"input":"2\n","output":"0\n"},{"input":"100\n","output":"25\n"},{"input":"200000\n","output":"17984\n"}]',
    1000,
    256
),
(
    6,
    'Palindrome Number（回文数判断）',
    'Easy',
    '给你一个整数 x，如果 x 是一个回文整数（正序和倒序读都一样），输出 true，否则输出 false。注意负数不可能是回文数。',
    '一行输入一个整数 x（-10^9 <= x <= 10^9）。',
    '输出 true 或 false。',
    '[{"input":"121\n","output":"true\n"},{"input":"-121\n","output":"false\n"}]',
    '[{"input":"121\n","output":"true\n"},{"input":"-121\n","output":"false\n"},{"input":"10\n","output":"false\n"},{"input":"0\n","output":"true\n"},{"input":"12321\n","output":"true\n"},{"input":"123456\n","output":"false\n"}]',
    2000,
    256
),
(
    7,
    'Binary Search（有序数组二分查找）',
    'Easy',
    '给定一个严格升序排列的整数数组 nums 和一个目标值 target，请使用二分查找返回 target 的 0-based 下标；如果不存在，输出 -1。',
    '第一行输入两个整数 N 和 target（1 <= N <= 100000）。第二行输入 N 个严格升序排列的整数。',
    '输出一个整数，表示目标下标或 -1。',
    '[{"input":"6 9\n-1 0 3 5 9 12\n","output":"4\n"},{"input":"6 2\n-1 0 3 5 9 12\n","output":"-1\n"}]',
    '[{"input":"6 9\n-1 0 3 5 9 12\n","output":"4\n"},{"input":"6 2\n-1 0 3 5 9 12\n","output":"-1\n"},{"input":"1 5\n5\n","output":"0\n"},{"input":"1 3\n5\n","output":"-1\n"},{"input":"5 -10\n-10 -5 0 5 10\n","output":"0\n"},{"input":"5 10\n-10 -5 0 5 10\n","output":"4\n"}]',
    2000,
    256
),
(
    8,
    'Maximum Subarray（最大子数组和）',
    'Medium',
    '给你一个整数数组 nums，请你找出一个具有最大和的连续子数组（子数组最少包含一个元素），输出其最大和。',
    '第一行输入一个整数 N（1 <= N <= 100000）。第二行输入 N 个整数。',
    '输出一个整数，表示最大连续子数组和。',
    '[{"input":"9\n-2 1 -3 4 -1 2 1 -5 4\n","output":"6\n"},{"input":"5\n5 4 -1 7 8\n","output":"23\n"}]',
    '[{"input":"9\n-2 1 -3 4 -1 2 1 -5 4\n","output":"6\n"},{"input":"1\n1\n","output":"1\n"},{"input":"5\n5 4 -1 7 8\n","output":"23\n"},{"input":"3\n-5 -2 -9\n","output":"-2\n"},{"input":"4\n-1 3 -2 4\n","output":"5\n"}]',
    2000,
    256
),
(
    9,
    'Merge Intervals（合并重叠区间）',
    'Medium',
    '以若干区间 [l, r] 表示一个集合，请合并所有重叠或端点相接的区间，并按左端点升序输出合并后的不相交区间。',
    '第一行输入一个整数 N（1 <= N <= 10000）。接下来 N 行每行两个整数 l 和 r（l <= r）。',
    '输出若干行，每行两个整数 l 和 r，以空格分隔。',
    '[{"input":"4\n1 3\n2 6\n8 10\n15 18\n","output":"1 6\n8 10\n15 18\n"},{"input":"2\n1 4\n4 5\n","output":"1 5\n"}]',
    '[{"input":"4\n1 3\n2 6\n8 10\n15 18\n","output":"1 6\n8 10\n15 18\n"},{"input":"2\n1 4\n4 5\n","output":"1 5\n"},{"input":"3\n1 10\n2 3\n4 8\n","output":"1 10\n"},{"input":"3\n6 8\n1 3\n2 4\n","output":"1 4\n6 8\n"},{"input":"1\n5 5\n","output":"5 5\n"}]',
    2000,
    256
),
(
    10,
    '0-1 Knapsack（0-1 背包问题）',
    'Medium',
    '有 N 件物品和一个容量为 W 的背包。每件物品只能选一次，第 i 件物品的重量为 w_i、价值为 v_i。求装入背包的物品总价值最大值。',
    '第一行输入两个整数 N 和 W（1 <= N <= 200，0 <= W <= 5000）。接下来 N 行每行两个整数 w_i 和 v_i。',
    '输出一个整数，表示最大总价值。',
    '[{"input":"3 4\n1 15\n3 20\n4 30\n","output":"35\n"},{"input":"4 5\n2 3\n1 2\n3 4\n2 2\n","output":"7\n"}]',
    '[{"input":"3 4\n1 15\n3 20\n4 30\n","output":"35\n"},{"input":"4 5\n2 3\n1 2\n3 4\n2 2\n","output":"7\n"},{"input":"2 3\n4 10\n5 20\n","output":"0\n"},{"input":"3 10\n5 10\n4 40\n6 30\n","output":"70\n"},{"input":"1 10\n10 99\n","output":"99\n"}]',
    2000,
    256
),
(
    11,
    'Shortest Path in Grid（网格最短路径）',
    'Medium',
    '给定一个 R × C 的 01 网格，0 表示可通行，1 表示障碍物。每次可向上下左右四个方向移动一步，求从左上角 (0, 0) 到右下角 (R-1, C-1) 的最少步数；若无法到达输出 -1。',
    '第一行输入两个整数 R 和 C（1 <= R, C <= 200）。接下来 R 行每行 C 个以空格分隔的 0 或 1。',
    '输出一个整数，表示最少步数或 -1。',
    '[{"input":"3 3\n0 0 0\n1 1 0\n0 0 0\n","output":"4\n"},{"input":"2 2\n0 1\n1 0\n","output":"-1\n"}]',
    '[{"input":"3 3\n0 0 0\n1 1 0\n0 0 0\n","output":"4\n"},{"input":"2 2\n0 1\n1 0\n","output":"-1\n"},{"input":"1 1\n0\n","output":"0\n"},{"input":"1 1\n1\n","output":"-1\n"},{"input":"3 4\n0 0 1 0\n0 0 0 0\n1 1 1 0\n","output":"5\n"}]',
    2000,
    256
),
(
    12,
    'Edit Distance（编辑距离）',
    'Hard',
    '给你两个仅含小写字母的字符串 word1 和 word2，你可以对一个单词进行插入、删除或替换一个字符的操作，请计算将 word1 转换成 word2 所使用的最少操作数。',
    '两行分别输入字符串 word1 和 word2（1 <= |word1|, |word2| <= 500）。',
    '输出一个整数，表示最少操作数。',
    '[{"input":"horse\nros\n","output":"3\n"},{"input":"intention\nexecution\n","output":"5\n"}]',
    '[{"input":"horse\nros\n","output":"3\n"},{"input":"intention\nexecution\n","output":"5\n"},{"input":"abc\nabc\n","output":"0\n"},{"input":"a\nb\n","output":"1\n"},{"input":"kitten\nsitting\n","output":"3\n"}]',
    2000,
    256
),
-- HOT100_APPEND_START
(
    13,
    'Group Anagrams（字母异位词分组）',
    'Medium',
    '给定一个包含 `n` 个仅由小写英文字母组成的单词列表，请将互为字母异位词的单词分到同一组。字母异位词是指由相同字母按不同顺序重排得到的字符串（各字母出现次数完全相同）。

为了保证输出唯一：
1. 每个组内的单词按字典序升序排列；
2. 所有分组按各组的第一个单词的字典序升序排列。',
    '第一行包含一个整数 `n`（`0 <= n <= 10000`），表示单词数量。
若 `n > 0`，第二行包含 `n` 个以空格分隔的仅含小写英文字母的单词，单个单词长度不超过 `100`。',
    '若 `n == 0`，输出 `NONE`。
否则按规定顺序输出所有分组，每组占一行，组内单词之间以单个空格分隔。',
    '[{"input": "6\neat tea tan ate nat bat\n", "output": "ate eat tea\nbat\nnat tan\n"}, {"input": "1\na\n", "output": "a\n"}]',
    '[{"input": "6\neat tea tan ate nat bat\n", "output": "ate eat tea\nbat\nnat tan\n"}, {"input": "1\na\n", "output": "a\n"}, {"input": "0\n", "output": "NONE\n"}, {"input": "4\nab ab ba abc\n", "output": "ab ab ba\nabc\n"}, {"input": "5\nzzz aaa bbb ccc ddd\n", "output": "aaa\nbbb\nccc\nddd\nzzz\n"}, {"input": "7\nlisten silent enlist inlets google gogole cat\n", "output": "cat\nenlist inlets listen silent\ngogole google\n"}]',
    2000,
    256
),
(
    14,
    'Longest Consecutive Sequence（最长连续序列）',
    'Medium',
    '给定一个未排序的整数数组 `nums`，请找出数字数值连续的最长序列的长度。序列中的元素不要求在原数组中连续出现，且重复数字不计入额外长度。

要求算法时间复杂度为 `O(n)`。',
    '第一行包含一个整数 `n`（`0 <= n <= 100000`）。
若 `n > 0`，第二行包含 `n` 个以空格分隔的整数 `nums[i]`（`-10^9 <= nums[i] <= 10^9`）。',
    '输出一个整数，表示最长连续序列的长度。当 `n == 0` 时输出 `0`。',
    '[{"input": "6\n100 4 200 1 3 2\n", "output": "4\n"}, {"input": "10\n0 3 7 2 5 8 4 6 0 1\n", "output": "9\n"}]',
    '[{"input": "6\n100 4 200 1 3 2\n", "output": "4\n"}, {"input": "10\n0 3 7 2 5 8 4 6 0 1\n", "output": "9\n"}, {"input": "0\n", "output": "0\n"}, {"input": "1\n-5\n", "output": "1\n"}, {"input": "5\n2 2 2 2 2\n", "output": "1\n"}, {"input": "8\n-10 -9 -8 1000000000 999999999 -7 5 6\n", "output": "4\n"}]',
    2000,
    256
),
(
    15,
    'Move Zeroes（移动零）',
    'Easy',
    '给定一个长度为 `n` 的整数数组 `nums`，请将其中所有的 `0` 移动到数组末尾，同时保持所有非零元素的相对顺序不变。要求在原数组上完成操作（空间复杂度 `O(1)`）。',
    '第一行包含一个整数 `n`（`1 <= n <= 100000`）。
第二行包含 `n` 个以空格分隔的整数 `nums[i]`（`-10^9 <= nums[i] <= 10^9`）。',
    '输出一行，包含移动零之后的 `n` 个整数，以单个空格分隔。',
    '[{"input": "5\n0 1 0 3 12\n", "output": "1 3 12 0 0\n"}, {"input": "1\n0\n", "output": "0\n"}]',
    '[{"input": "5\n0 1 0 3 12\n", "output": "1 3 12 0 0\n"}, {"input": "1\n0\n", "output": "0\n"}, {"input": "1\n7\n", "output": "7\n"}, {"input": "4\n0 0 0 0\n", "output": "0 0 0 0\n"}, {"input": "5\n-1 0 -2 3 0\n", "output": "-1 -2 3 0 0\n"}, {"input": "6\n0 0 1 2 3 4\n", "output": "1 2 3 4 0 0\n"}]',
    2000,
    256
),
(
    16,
    'Container With Most Water（盛最多水的容器）',
    'Medium',
    '给定长度为 `n` 的非负整数数组 `height`，每个元素表示坐标 `(i, 0)` 到 `(i, height[i])` 处的一条垂线。请选出两条不同的垂线与 x 轴共同构成一个容器，使容器能够容纳最多的水。

容积计算公式为 `min(height[i], height[j]) * (j - i)`（`i < j`）。容器不可倾斜。',
    '第一行包含一个整数 `n`（`2 <= n <= 100000`）。
第二行包含 `n` 个以空格分隔的非负整数 `height[i]`（`0 <= height[i] <= 10^9`）。',
    '输出一个整数，表示最大储水量。',
    '[{"input": "9\n1 8 6 2 5 4 8 3 7\n", "output": "49\n"}, {"input": "2\n1 1\n", "output": "1\n"}]',
    '[{"input": "9\n1 8 6 2 5 4 8 3 7\n", "output": "49\n"}, {"input": "2\n1 1\n", "output": "1\n"}, {"input": "3\n0 0 0\n", "output": "0\n"}, {"input": "5\n5 4 3 2 1\n", "output": "6\n"}, {"input": "6\n1 2 4 3 100 100\n", "output": "100\n"}, {"input": "4\n1000000000 1 1 1000000000\n", "output": "3000000000\n"}]',
    2000,
    256
),
(
    17,
    '3Sum（三数之和）',
    'Medium',
    '给定一个包含 `n` 个整数的数组 `nums`，请找出所有满足 `i < j < k` 且 `nums[i] + nums[j] + nums[k] == 0` 的不重复三元组。

为了保证输出唯一：每个三元组内部按升序排列，所有三元组整体按字典序升序排列，且不包含重复三元组。',
    '第一行包含一个整数 `n`（`1 <= n <= 3000`）。
第二行包含 `n` 个以空格分隔的整数 `nums[i]`（`-10^9 <= nums[i] <= 10^9`）。',
    '若存在满足条件的三元组，按字典序升序每行输出一个三元组（三个整数间以单个空格分隔）；
若不存在，输出 `NONE`。',
    '[{"input": "6\n-1 0 1 2 -1 -4\n", "output": "-1 -1 2\n-1 0 1\n"}, {"input": "3\n0 1 1\n", "output": "NONE\n"}]',
    '[{"input": "6\n-1 0 1 2 -1 -4\n", "output": "-1 -1 2\n-1 0 1\n"}, {"input": "3\n0 1 1\n", "output": "NONE\n"}, {"input": "3\n0 0 0\n", "output": "0 0 0\n"}, {"input": "6\n0 0 0 0 0 0\n", "output": "0 0 0\n"}, {"input": "1\n0\n", "output": "NONE\n"}, {"input": "8\n-4 -2 -2 -2 0 1 2 2\n", "output": "-4 2 2\n-2 0 2\n"}]',
    2000,
    256
),
(
    18,
    'Trapping Rain Water（接雨水）',
    'Hard',
    '给定 `n` 个非负整数 `height[i]`，表示宽度为 `1` 的柱子高度。请计算下雨后这些柱子之间总共能够接到多少单位的雨水。',
    '第一行包含一个整数 `n`（`0 <= n <= 100000`）。
若 `n > 0`，第二行包含 `n` 个以空格分隔的非负整数 `height[i]`（`0 <= height[i] <= 10^9`）。',
    '输出一个整数，表示能接到的雨水总量。',
    '[{"input": "12\n0 1 0 2 1 0 1 3 2 1 2 1\n", "output": "6\n"}, {"input": "6\n4 2 0 3 2 5\n", "output": "9\n"}]',
    '[{"input": "12\n0 1 0 2 1 0 1 3 2 1 2 1\n", "output": "6\n"}, {"input": "6\n4 2 0 3 2 5\n", "output": "9\n"}, {"input": "0\n", "output": "0\n"}, {"input": "1\n5\n", "output": "0\n"}, {"input": "5\n1 2 3 4 5\n", "output": "0\n"}, {"input": "4\n1000000000 0 0 1000000000\n", "output": "2000000000\n"}]',
    2000,
    256
),
(
    19,
    'Longest Substring Without Repeating Characters（无重复字符的最长子串）',
    'Medium',
    '给定一个字符串 `s`（可能包含字母、数字、符号及空格），请找出其中不包含重复字符的最长连续子串的长度。',
    '输入仅一行，表示字符串 `s`（长度 `0 <= |s| <= 100000`，仅含可打印 ASCII 字符，可能包含空格；若输入为空行则视为空串，答案为 `0`）。',
    '输出一个整数，表示无重复字符的最长子串的长度。',
    '[{"input": "abcabcbb\n", "output": "3\n"}, {"input": "bbbbb\n", "output": "1\n"}]',
    '[{"input": "abcabcbb\n", "output": "3\n"}, {"input": "bbbbb\n", "output": "1\n"}, {"input": "pwwkew\n", "output": "3\n"}, {"input": " \n", "output": "1\n"}, {"input": "a b!c a@b#\n", "output": "7\n"}, {"input": "abcdefg1234567\n", "output": "14\n"}]',
    2000,
    256
),
(
    20,
    'Find All Anagrams in a String（找到字符串中所有字母异位词）',
    'Medium',
    '给定两个仅由小写英文字母组成的字符串 `s` 和 `p`，请找出 `s` 中所有是 `p` 的字母异位词的子串，并按升序返回这些子串的起始下标（从 `0` 开始计数）。',
    '第一行包含字符串 `s`（`1 <= |s| <= 100000`）。
第二行包含字符串 `p`（`1 <= |p| <= 100000`）。
两个字符串均只包含小写英文字母。',
    '若存在匹配的起始下标，按升序输出一行，下标之间以单个空格分隔；
若不存在，输出 `NONE`。',
    '[{"input": "cbaebabacd\nabc\n", "output": "0 6\n"}, {"input": "abab\nab\n", "output": "0 1 2\n"}]',
    '[{"input": "cbaebabacd\nabc\n", "output": "0 6\n"}, {"input": "abab\nab\n", "output": "0 1 2\n"}, {"input": "ab\nabcd\n", "output": "NONE\n"}, {"input": "a\na\n", "output": "0\n"}, {"input": "aaaaa\nb\n", "output": "NONE\n"}, {"input": "baa\naa\n", "output": "1\n"}]',
    2000,
    256
),
(
    21,
    'Subarray Sum Equals K（和为 K 的子数组）',
    'Medium',
    '给定一个包含 `n` 个整数的数组 `nums`（可能含有负数和 `0`）以及一个目标整数 `k`，请统计该数组中元素之和恰好等于 `k` 的连续非空子数组的个数。',
    '第一行包含两个整数 `n` 和 `k`（`1 <= n <= 100000`，`-10^14 <= k <= 10^14`）。
第二行包含 `n` 个以空格分隔的整数 `nums[i]`（`-10^9 <= nums[i] <= 10^9`）。',
    '输出一个整数，表示和为 `k` 的连续非空子数组个数。',
    '[{"input": "3 2\n1 1 1\n", "output": "2\n"}, {"input": "3 3\n1 2 3\n", "output": "2\n"}]',
    '[{"input": "3 2\n1 1 1\n", "output": "2\n"}, {"input": "3 3\n1 2 3\n", "output": "2\n"}, {"input": "4 0\n0 0 0 0\n", "output": "10\n"}, {"input": "5 0\n1 -1 1 -1 1\n", "output": "6\n"}, {"input": "1 5\n5\n", "output": "1\n"}, {"input": "4 3000000000\n1000000000 1000000000 1000000000 0\n", "output": "2\n"}]',
    2000,
    256
),
(
    22,
    'Sliding Window Maximum（滑动窗口最大值）',
    'Hard',
    '给定一个长度为 `n` 的整数数组 `nums` 和一个整数窗口大小 `k`。窗口从数组最左侧开始每次向右滑动一格，请输出每个窗口中的最大值。',
    '第一行包含两个整数 `n` 和 `k`（`1 <= k <= n <= 100000`）。
第二行包含 `n` 个以空格分隔的整数 `nums[i]`（`-10^9 <= nums[i] <= 10^9`）。',
    '输出一行，包含 `n - k + 1` 个整数（每个窗口的最大值），以单个空格分隔。',
    '[{"input": "8 3\n1 3 -1 -3 5 3 6 7\n", "output": "3 3 5 5 6 7\n"}, {"input": "1 1\n1\n", "output": "1\n"}]',
    '[{"input": "8 3\n1 3 -1 -3 5 3 6 7\n", "output": "3 3 5 5 6 7\n"}, {"input": "1 1\n1\n", "output": "1\n"}, {"input": "5 5\n-3 -1 -7 -2 -5\n", "output": "-1\n"}, {"input": "5 1\n4 -2 0 9 3\n", "output": "4 -2 0 9 3\n"}, {"input": "6 2\n9 8 7 6 5 4\n", "output": "9 8 7 6 5\n"}, {"input": "6 3\n2 2 2 1 1 3\n", "output": "2 2 2 3\n"}]',
    2000,
    256
),
(
    23,
    'Minimum Window Substring（最小覆盖子串）',
    'Hard',
    '给定两个仅包含英文字母（区分大小写）的字符串 `s` 和 `t`，请在 `s` 中找出包含 `t` 中所有字符（包含重复次数）的最短连续子串。题目数据保证若存在答案则唯一。',
    '第一行包含字符串 `s`（`1 <= |s| <= 100000`）。
第二行包含字符串 `t`（`1 <= |t| <= 100000`）。
两个字符串仅由大小写英文字母组成。',
    '输出满足条件的最短连续子串；若不存在这样的子串，输出 `NONE`。',
    '[{"input": "ADOBECODEBANC\nABC\n", "output": "BANC\n"}, {"input": "a\na\n", "output": "a\n"}]',
    '[{"input": "ADOBECODEBANC\nABC\n", "output": "BANC\n"}, {"input": "a\na\n", "output": "a\n"}, {"input": "a\naa\n", "output": "NONE\n"}, {"input": "aaflslflsldkalskaaa\naaa\n", "output": "aaa\n"}, {"input": "AbCdEf\naBc\n", "output": "NONE\n"}, {"input": "aBbcAAbC\nABC\n", "output": "BbcAAbC\n"}]',
    2000,
    256
),
(
    24,
    'Rotate Array（轮转数组）',
    'Medium',
    '给定一个长度为 `n` 的整数数组 `nums` 和一个非负整数 `k`，请将数组中的元素向右轮转 `k` 个位置（即原下标 `i` 的元素移动到 `(i + k) mod n`）。',
    '第一行包含两个整数 `n` 和 `k`（`1 <= n <= 100000`，`0 <= k <= 10^9`）。
第二行包含 `n` 个以空格分隔的整数 `nums[i]`（`-10^9 <= nums[i] <= 10^9`）。',
    '输出一行，包含轮转后的 `n` 个整数，以单个空格分隔。',
    '[{"input": "7 3\n1 2 3 4 5 6 7\n", "output": "5 6 7 1 2 3 4\n"}, {"input": "4 2\n-1 -100 3 99\n", "output": "3 99 -1 -100\n"}]',
    '[{"input": "7 3\n1 2 3 4 5 6 7\n", "output": "5 6 7 1 2 3 4\n"}, {"input": "4 2\n-1 -100 3 99\n", "output": "3 99 -1 -100\n"}, {"input": "1 1000000000\n42\n", "output": "42\n"}, {"input": "5 0\n1 2 3 4 5\n", "output": "1 2 3 4 5\n"}, {"input": "5 12\n1 2 3 4 5\n", "output": "4 5 1 2 3\n"}, {"input": "3 3\n10 20 30\n", "output": "10 20 30\n"}]',
    2000,
    256
),
(
    25,
    'Product of Array Except Self（除自身以外数组的乘积）',
    'Medium',
    '给定一个长度为 `n` 的整数数组 `nums`，请返回一个数组 `answer`，其中 `answer[i]` 等于 `nums` 中除 `nums[i]` 之外其余所有元素的乘积。要求**不使用除法**，且时间复杂度为 `O(n)`。',
    '第一行包含一个整数 `n`（`2 <= n <= 100000`）。
第二行包含 `n` 个以空格分隔的整数 `nums[i]`。输入数据保证所有输出值均在 64 位有符号整数范围内。',
    '输出一行，包含 `n` 个整数 `answer[i]`，以单个空格分隔。',
    '[{"input": "4\n1 2 3 4\n", "output": "24 12 8 6\n"}, {"input": "5\n-1 1 0 -3 3\n", "output": "0 0 9 0 0\n"}]',
    '[{"input": "4\n1 2 3 4\n", "output": "24 12 8 6\n"}, {"input": "5\n-1 1 0 -3 3\n", "output": "0 0 9 0 0\n"}, {"input": "4\n0 1 2 0\n", "output": "0 0 0 0\n"}, {"input": "2\n-5 7\n", "output": "7 -5\n"}, {"input": "4\n-1 -2 -3 -4\n", "output": "-24 -12 -8 -6\n"}, {"input": "5\n1000 1000 1000 1000 1\n", "output": "1000000000 1000000000 1000000000 1000000000 1000000000000\n"}]',
    2000,
    256
),
(
    26,
    'First Missing Positive（缺失的第一个正数）',
    'Hard',
    '给定一个长度为 `n` 的未排序整数数组 `nums`（可能包含负数、零和重复值），请找出其中没有出现的最小正整数（从 `1` 开始）。

要求时间复杂度为 `O(n)`，且只使用常数级额外空间。',
    '第一行包含一个整数 `n`（`1 <= n <= 100000`）。
第二行包含 `n` 个以空格分隔的整数 `nums[i]`（`-10^9 <= nums[i] <= 10^9`）。',
    '输出一个正整数，表示数组中缺失的最小正整数。',
    '[{"input": "3\n1 2 0\n", "output": "3\n"}, {"input": "4\n3 4 -1 1\n", "output": "2\n"}]',
    '[{"input": "3\n1 2 0\n", "output": "3\n"}, {"input": "4\n3 4 -1 1\n", "output": "2\n"}, {"input": "5\n7 8 9 11 12\n", "output": "1\n"}, {"input": "1\n1\n", "output": "2\n"}, {"input": "4\n1 1 2 2\n", "output": "3\n"}, {"input": "5\n-10 -5 0 2 1\n", "output": "3\n"}]',
    2000,
    256
),
(
    27,
    'Set Matrix Zeroes（矩阵置零）',
    'Medium',
    '给定一个 `m x n` 的整数矩阵。如果某个元素为 `0`，则将其所在的整行和整列的所有元素都置为 `0`。要求在原地完成操作（只使用 `O(1)` 额外空间）。',
    '第一行包含两个整数 `m` 和 `n`（`1 <= m, n <= 500`）。
接下来 `m` 行，每行包含 `n` 个以空格分隔的整数。',
    '输出置零后的 `m x n` 矩阵，共 `m` 行，每行 `n` 个整数，以单个空格分隔。',
    '[{"input": "3 3\n1 1 1\n1 0 1\n1 1 1\n", "output": "1 0 1\n0 0 0\n1 0 1\n"}, {"input": "3 4\n0 1 2 0\n3 4 5 2\n1 3 1 5\n", "output": "0 0 0 0\n0 4 5 0\n0 3 1 0\n"}]',
    '[{"input": "3 3\n1 1 1\n1 0 1\n1 1 1\n", "output": "1 0 1\n0 0 0\n1 0 1\n"}, {"input": "3 4\n0 1 2 0\n3 4 5 2\n1 3 1 5\n", "output": "0 0 0 0\n0 4 5 0\n0 3 1 0\n"}, {"input": "1 1\n0\n", "output": "0\n"}, {"input": "2 2\n1 2\n3 4\n", "output": "1 2\n3 4\n"}, {"input": "1 4\n1 0 3 4\n", "output": "0 0 0 0\n"}, {"input": "4 1\n1\n2\n0\n4\n", "output": "0\n0\n0\n0\n"}]',
    2000,
    256
),
(
    28,
    'Spiral Matrix（螺旋矩阵）',
    'Medium',
    '给定一个 `m x n` 的整数矩阵，请按照从左上角开始、顺时针螺旋向内的顺序返回矩阵中的所有元素。',
    '第一行包含两个整数 `m` 和 `n`（`1 <= m, n <= 500`）。
接下来 `m` 行，每行包含 `n` 个以空格分隔的整数。',
    '输出一行，包含按顺时针螺旋顺序排列的 `m * n` 个整数，以单个空格分隔。',
    '[{"input": "3 3\n1 2 3\n4 5 6\n7 8 9\n", "output": "1 2 3 6 9 8 7 4 5\n"}, {"input": "3 4\n1 2 3 4\n5 6 7 8\n9 10 11 12\n", "output": "1 2 3 4 8 12 11 10 9 5 6 7\n"}]',
    '[{"input": "3 3\n1 2 3\n4 5 6\n7 8 9\n", "output": "1 2 3 6 9 8 7 4 5\n"}, {"input": "3 4\n1 2 3 4\n5 6 7 8\n9 10 11 12\n", "output": "1 2 3 4 8 12 11 10 9 5 6 7\n"}, {"input": "1 1\n99\n", "output": "99\n"}, {"input": "1 5\n1 2 3 4 5\n", "output": "1 2 3 4 5\n"}, {"input": "4 1\n1\n2\n3\n4\n", "output": "1 2 3 4\n"}, {"input": "2 3\n-1 -2 -3\n4 5 6\n", "output": "-1 -2 -3 6 5 4\n"}]',
    2000,
    256
),
(
    29,
    'Rotate Image（旋转图像）',
    'Medium',
    '给定一个 `n x n` 的二维整数矩阵表示一幅图像，请将其**顺时针旋转 90 度**。要求在原地完成旋转，不要额外申请另一个矩阵。',
    '第一行包含一个整数 `n`（`1 <= n <= 500`）。
接下来 `n` 行，每行包含 `n` 个以空格分隔的整数。',
    '输出顺时针旋转 90 度后的 `n x n` 矩阵，共 `n` 行，每行 `n` 个整数，以单个空格分隔。',
    '[{"input": "3\n1 2 3\n4 5 6\n7 8 9\n", "output": "7 4 1\n8 5 2\n9 6 3\n"}, {"input": "4\n5 1 9 11\n2 4 8 10\n13 3 6 7\n15 14 12 16\n", "output": "15 13 2 5\n14 3 4 1\n12 6 8 9\n16 7 10 11\n"}]',
    '[{"input": "3\n1 2 3\n4 5 6\n7 8 9\n", "output": "7 4 1\n8 5 2\n9 6 3\n"}, {"input": "4\n5 1 9 11\n2 4 8 10\n13 3 6 7\n15 14 12 16\n", "output": "15 13 2 5\n14 3 4 1\n12 6 8 9\n16 7 10 11\n"}, {"input": "1\n42\n", "output": "42\n"}, {"input": "2\n1 2\n3 4\n", "output": "3 1\n4 2\n"}, {"input": "3\n-1 0 1\n-2 0 2\n-3 0 3\n", "output": "-3 -2 -1\n0 0 0\n3 2 1\n"}, {"input": "5\n1 2 3 4 5\n6 7 8 9 10\n11 12 13 14 15\n16 17 18 19 20\n21 22 23 24 25\n", "output": "21 16 11 6 1\n22 17 12 7 2\n23 18 13 8 3\n24 19 14 9 4\n25 20 15 10 5\n"}]',
    2000,
    256
),
(
    30,
    'Search a 2D Matrix II（搜索二维矩阵 II）',
    'Medium',
    '给定一个 `m x n` 的整数矩阵 `matrix` 以及一个目标整数 `target`。该矩阵具有如下性质：
- 每一行中的元素从左到右升序排列；
- 每一列中的元素从上到下升序排列。

请高效判断 `target` 是否存在于该矩阵中。',
    '第一行包含三个整数 `m`、`n`、`target`（`1 <= m, n <= 1000`，`-10^9 <= target <= 10^9`）。
接下来 `m` 行，每行包含 `n` 个以空格分隔的整数。',
    '若 `target` 存在于矩阵中，输出 `true`；否则输出 `false`。',
    '[{"input": "5 5 5\n1 4 7 11 15\n2 5 8 12 19\n3 6 9 16 22\n10 13 14 17 24\n18 21 23 26 30\n", "output": "true\n"}, {"input": "5 5 20\n1 4 7 11 15\n2 5 8 12 19\n3 6 9 16 22\n10 13 14 17 24\n18 21 23 26 30\n", "output": "false\n"}]',
    '[{"input": "5 5 5\n1 4 7 11 15\n2 5 8 12 19\n3 6 9 16 22\n10 13 14 17 24\n18 21 23 26 30\n", "output": "true\n"}, {"input": "5 5 20\n1 4 7 11 15\n2 5 8 12 19\n3 6 9 16 22\n10 13 14 17 24\n18 21 23 26 30\n", "output": "false\n"}, {"input": "1 1 -10\n-10\n", "output": "true\n"}, {"input": "1 1 -9\n-10\n", "output": "false\n"}, {"input": "2 4 30\n1 4 7 11\n2 5 8 30\n", "output": "true\n"}, {"input": "3 3 -5\n-10 -8 -4\n-6 -3 0\n-1 2 5\n", "output": "false\n"}]',
    2000,
    256
),
(
    31,
    'Intersection of Two Linked Lists（相交链表）',
    'Easy',
    '给定一个由 `N` 个节点（编号 `0` 到 `N-1`）组成的链表节点池，以及两条单链表的头节点编号 `headA` 和 `headB`。每个节点包含一个整数值 `val` 和后继节点编号 `next`（`-1` 表示空指针）。

请找出两条链表在节点**编号（内存地址）**意义上的第一个相交节点，并输出该节点的值；若两条链表不相交，则输出 `NONE`。注意：两条链表即使节点值相同，只要节点编号不同就不算相交。',
    '第一行包含三个整数 `N headA headB`（`0 <= N <= 10^5`，`-1 <= headA, headB < N`），其中 `-1` 表示空链表。
接下来 `N` 行，第 `i` 行（`0 <= i < N`）包含两个整数 `val next`，表示编号为 `i` 的节点的值和后继节点编号（`-1 <= next < N`）。
保证从 `headA` 和 `headB` 出发均无环。',
    '输出一行：第一个相交节点的整数值；若不相交，输出 `NONE`。',
    '[{"input": "8 0 2\n4 1\n1 5\n5 3\n6 4\n1 5\n8 6\n4 7\n5 -1\n", "output": "8\n"}, {"input": "5 0 3\n2 1\n6 2\n4 -1\n1 4\n5 -1\n", "output": "NONE\n"}]',
    '[{"input": "8 0 2\n4 1\n1 5\n5 3\n6 4\n1 5\n8 6\n4 7\n5 -1\n", "output": "8\n"}, {"input": "5 0 3\n2 1\n6 2\n4 -1\n1 4\n5 -1\n", "output": "NONE\n"}, {"input": "5 0 2\n7 1\n7 4\n7 3\n7 4\n7 -1\n", "output": "7\n"}, {"input": "2 0 -1\n10 1\n20 -1\n", "output": "NONE\n"}, {"input": "3 0 0\n-42 1\n5 2\n9 -1\n", "output": "-42\n"}, {"input": "10 0 8\n1 1\n2 2\n3 3\n4 4\n5 5\n6 6\n7 7\n8 9\n99 9\n-1000000000 -1\n", "output": "-1000000000\n"}]',
    2000,
    256
),
(
    32,
    'Reverse Linked List（反转链表）',
    'Easy',
    '给定一条包含 `n` 个整数节点的单链表，请将其原地反转，并按顺序输出反转后的节点值。若链表为空（`n = 0`），请输出 `EMPTY`。',
    '第一行包含一个整数 `n`（`0 <= n <= 10^5`）。
若 `n > 0`，第二行包含 `n` 个以空格分隔的整数，依次为链表节点值（`-10^9 <= a_i <= 10^9`）。',
    '输出一行：反转后的节点值（以单个空格分隔）；若 `n = 0`，输出 `EMPTY`。',
    '[{"input": "5\n1 2 3 4 5\n", "output": "5 4 3 2 1\n"}, {"input": "2\n1 2\n", "output": "2 1\n"}]',
    '[{"input": "5\n1 2 3 4 5\n", "output": "5 4 3 2 1\n"}, {"input": "2\n1 2\n", "output": "2 1\n"}, {"input": "0\n", "output": "EMPTY\n"}, {"input": "1\n42\n", "output": "42\n"}, {"input": "6\n-1000000000 0 5 5 -3 1000000000\n", "output": "1000000000 -3 5 5 0 -1000000000\n"}, {"input": "100\n1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 43 44 45 46 47 48 49 50 51 52 53 54 55 56 57 58 59 60 61 62 63 64 65 66 67 68 69 70 71 72 73 74 75 76 77 78 79 80 81 82 83 84 85 86 87 88 89 90 91 92 93 94 95 96 97 98 99 100\n", "output": "100 99 98 97 96 95 94 93 92 91 90 89 88 87 86 85 84 83 82 81 80 79 78 77 76 75 74 73 72 71 70 69 68 67 66 65 64 63 62 61 60 59 58 57 56 55 54 53 52 51 50 49 48 47 46 45 44 43 42 41 40 39 38 37 36 35 34 33 32 31 30 29 28 27 26 25 24 23 22 21 20 19 18 17 16 15 14 13 12 11 10 9 8 7 6 5 4 3 2 1\n"}]',
    2000,
    256
),
(
    33,
    'Palindrome Linked List（回文链表）',
    'Easy',
    '给定一条包含 `n` 个整数节点的单链表，请判断它是否为回文链表（正序与反序节点值序列完全相同）。约定空链表（`n = 0`）和单节点链表（`n = 1`）均为回文链表。',
    '第一行包含一个整数 `n`（`0 <= n <= 10^5`）。
若 `n > 0`，第二行包含 `n` 个以空格分隔的整数（`-10^9 <= a_i <= 10^9`）。',
    '输出一行：若是回文链表输出 `true`，否则输出 `false`。',
    '[{"input": "4\n1 2 2 1\n", "output": "true\n"}, {"input": "2\n1 2\n", "output": "false\n"}]',
    '[{"input": "4\n1 2 2 1\n", "output": "true\n"}, {"input": "2\n1 2\n", "output": "false\n"}, {"input": "0\n", "output": "true\n"}, {"input": "1\n-7\n", "output": "true\n"}, {"input": "5\n-3 0 9 0 -3\n", "output": "true\n"}, {"input": "100\n1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 43 44 45 46 47 48 49 999 998 49 48 47 46 45 44 43 42 41 40 39 38 37 36 35 34 33 32 31 30 29 28 27 26 25 24 23 22 21 20 19 18 17 16 15 14 13 12 11 10 9 8 7 6 5 4 3 2 1\n", "output": "false\n"}]',
    2000,
    256
),
(
    34,
    'Linked List Cycle（环形链表）',
    'Easy',
    '给定一条包含 `n` 个节点的单链表，以及尾节点 `next` 指针连回的位置 `pos`（0-based 下标；`-1` 表示尾节点指向空，即无环）。请判断该链表中是否存在环。',
    '第一行包含两个整数 `n pos`（`0 <= n <= 10^5`，`-1 <= pos < n`）。
若 `n > 0`，第二行包含 `n` 个以空格分隔的整数，表示节点值（`-10^9 <= a_i <= 10^9`）。',
    '输出一行：若存在环输出 `true`，否则输出 `false`。',
    '[{"input": "4 1\n3 2 0 -4\n", "output": "true\n"}, {"input": "1 -1\n1\n", "output": "false\n"}]',
    '[{"input": "4 1\n3 2 0 -4\n", "output": "true\n"}, {"input": "1 -1\n1\n", "output": "false\n"}, {"input": "0 -1\n", "output": "false\n"}, {"input": "1 0\n99\n", "output": "true\n"}, {"input": "5 -1\n1 1 1 1 1\n", "output": "false\n"}, {"input": "50 49\n0 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 43 44 45 46 47 48 49\n", "output": "true\n"}]',
    2000,
    256
),
(
    35,
    'Linked List Cycle II（环形链表 II）',
    'Medium',
    '给定一条包含 `n` 个节点的单链表以及尾节点连回的 0-based 下标 `pos`（`-1` 表示无环）。若链表中存在环，请返回入环的第一个节点的 0-based 下标；否则输出 `-1`。',
    '第一行包含两个整数 `n pos`（`0 <= n <= 10^5`，`-1 <= pos < n`）。
若 `n > 0`，第二行包含 `n` 个以空格分隔的整数，表示节点值（`-10^9 <= a_i <= 10^9`）。',
    '输出一行：入环节点的 0-based 下标；若无环，输出 `-1`。',
    '[{"input": "4 1\n3 2 0 -4\n", "output": "1\n"}, {"input": "2 0\n1 2\n", "output": "0\n"}]',
    '[{"input": "4 1\n3 2 0 -4\n", "output": "1\n"}, {"input": "2 0\n1 2\n", "output": "0\n"}, {"input": "0 -1\n", "output": "-1\n"}, {"input": "1 0\n-5\n", "output": "0\n"}, {"input": "5 -1\n2 2 2 2 2\n", "output": "-1\n"}, {"input": "60 23\n0 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 43 44 45 46 47 48 49 50 51 52 53 54 55 56 57 58 59\n", "output": "23\n"}]',
    2000,
    256
),
(
    36,
    'Merge Two Sorted Lists（合并两个有序链表）',
    'Easy',
    '给定两条按非降序排列的单链表，长度分别为 `n` 和 `m`。请将它们合并为一条新的非降序单链表并输出所有节点值；若两条链表都为空，输出 `EMPTY`。',
    '第一行包含两个整数 `n m`（`0 <= n, m <= 10^5`）。
若 `n > 0`，下一行包含 `n` 个非降序整数。
若 `m > 0`，下一行包含 `m` 个非降序整数（所有节点值满足 `-10^9 <= a_i <= 10^9`）。',
    '输出一行：合并后的非降序节点值（以单个空格分隔）；若为空，输出 `EMPTY`。',
    '[{"input": "3 3\n1 2 4\n1 3 4\n", "output": "1 1 2 3 4 4\n"}, {"input": "0 1\n0\n", "output": "0\n"}]',
    '[{"input": "3 3\n1 2 4\n1 3 4\n", "output": "1 1 2 3 4 4\n"}, {"input": "0 1\n0\n", "output": "0\n"}, {"input": "0 0\n", "output": "EMPTY\n"}, {"input": "3 0\n-5 0 5\n", "output": "-5 0 5\n"}, {"input": "4 4\n-10 -5 -5 100\n-10 -8 0 100\n", "output": "-10 -10 -8 -5 -5 0 100 100\n"}, {"input": "25 25\n0 2 4 6 8 10 12 14 16 18 20 22 24 26 28 30 32 34 36 38 40 42 44 46 48\n1 3 5 7 9 11 13 15 17 19 21 23 25 27 29 31 33 35 37 39 41 43 45 47 49\n", "output": "0 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 43 44 45 46 47 48 49\n"}]',
    2000,
    256
),
(
    37,
    'Add Two Numbers（两数相加）',
    'Medium',
    '给定两个非空单链表，分别表示两个非负整数。数字的每一位按**逆序**存储（即表头为个位），每个节点只存一个 `0..9` 的数字。
请计算这两个整数的和，并以同样的逆序链表形式输出各位数字。除数字 `0` 本身外，输入保证不含前导零。',
    '第一行包含两个整数 `n m`（`1 <= n, m <= 10^5`）。
第二行包含 `n` 个整数（`0..9`），表示第一个数的逆序各位。
第三行包含 `m` 个整数（`0..9`），表示第二个数的逆序各位。',
    '输出一行：两数之和按逆序排列的各位数字，以单个空格分隔。',
    '[{"input": "3 3\n2 4 3\n5 6 4\n", "output": "7 0 8\n"}, {"input": "7 4\n9 9 9 9 9 9 9\n9 9 9 9\n", "output": "8 9 9 9 0 0 0 1\n"}]',
    '[{"input": "3 3\n2 4 3\n5 6 4\n", "output": "7 0 8\n"}, {"input": "7 4\n9 9 9 9 9 9 9\n9 9 9 9\n", "output": "8 9 9 9 0 0 0 1\n"}, {"input": "1 1\n0\n0\n", "output": "0\n"}, {"input": "4 1\n9 9 9 9\n1\n", "output": "0 0 0 0 1\n"}, {"input": "1 1\n5\n5\n", "output": "0 1\n"}, {"input": "40 40\n9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9\n1 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0\n", "output": "0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 1\n"}]',
    2000,
    256
),
(
    38,
    'Remove Nth Node From End of List（删除链表的倒数第 N 个结点）',
    'Medium',
    '给定一条长度为 `len` 的单链表和整数 `k`（`1 <= k <= len`），请删除链表的倒数第 `k` 个节点，并按顺序输出剩余节点值；若删除后链表为空，输出 `EMPTY`。',
    '第一行包含两个整数 `len k`（`1 <= len <= 10^5`，`1 <= k <= len`）。
第二行包含 `len` 个以空格分隔的整数（`-10^9 <= a_i <= 10^9`）。',
    '输出一行：删除后的节点值（以单个空格分隔）；若为空，输出 `EMPTY`。',
    '[{"input": "5 2\n1 2 3 4 5\n", "output": "1 2 3 5\n"}, {"input": "1 1\n1\n", "output": "EMPTY\n"}]',
    '[{"input": "5 2\n1 2 3 4 5\n", "output": "1 2 3 5\n"}, {"input": "1 1\n1\n", "output": "EMPTY\n"}, {"input": "5 5\n10 20 30 40 50\n", "output": "20 30 40 50\n"}, {"input": "5 1\n-5 -4 -3 -2 -1\n", "output": "-5 -4 -3 -2\n"}, {"input": "4 2\n7 7 7 7\n", "output": "7 7 7\n"}, {"input": "60 30\n1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 43 44 45 46 47 48 49 50 51 52 53 54 55 56 57 58 59 60\n", "output": "1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 32 33 34 35 36 37 38 39 40 41 42 43 44 45 46 47 48 49 50 51 52 53 54 55 56 57 58 59 60\n"}]',
    2000,
    256
),
(
    39,
    'Swap Nodes in Pairs（两两交换链表中的节点）',
    'Medium',
    '给定一条包含 `n` 个节点的单链表，请两两交换相邻的节点（要求修改指针连接而非仅交换节点值）。若节点数为奇数，最后一个节点保持在末尾不动；若 `n = 0`，输出 `EMPTY`。',
    '第一行包含一个整数 `n`（`0 <= n <= 10^5`）。
若 `n > 0`，第二行包含 `n` 个以空格分隔的整数（`-10^9 <= a_i <= 10^9`）。',
    '输出一行：交换后的节点值（以单个空格分隔）；若为空，输出 `EMPTY`。',
    '[{"input": "4\n1 2 3 4\n", "output": "2 1 4 3\n"}, {"input": "3\n1 2 3\n", "output": "2 1 3\n"}]',
    '[{"input": "4\n1 2 3 4\n", "output": "2 1 4 3\n"}, {"input": "3\n1 2 3\n", "output": "2 1 3\n"}, {"input": "0\n", "output": "EMPTY\n"}, {"input": "1\n99\n", "output": "99\n"}, {"input": "6\n-1 -1 5 -9 0 1000000000\n", "output": "-1 -1 -9 5 1000000000 0\n"}, {"input": "51\n1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 43 44 45 46 47 48 49 50 51\n", "output": "2 1 4 3 6 5 8 7 10 9 12 11 14 13 16 15 18 17 20 19 22 21 24 23 26 25 28 27 30 29 32 31 34 33 36 35 38 37 40 39 42 41 44 43 46 45 48 47 50 49 51\n"}]',
    2000,
    256
),
(
    40,
    'Reverse Nodes in k-Group（K 个一组翻转链表）',
    'Hard',
    '给定一条包含 `n` 个节点的单链表和正整数 `k`，请每 `k` 个节点为一组进行原地翻转。若最后剩余节点数量不足 `k` 个，则保持原有顺序不变。若 `n = 0`，输出 `EMPTY`。',
    '第一行包含两个整数 `n k`（`0 <= n <= 10^5`，`1 <= k <= 10^5`）。
若 `n > 0`，第二行包含 `n` 个以空格分隔的整数（`-10^9 <= a_i <= 10^9`）。',
    '输出一行：按组翻转后的节点值（以单个空格分隔）；若为空，输出 `EMPTY`。',
    '[{"input": "5 2\n1 2 3 4 5\n", "output": "2 1 4 3 5\n"}, {"input": "5 3\n1 2 3 4 5\n", "output": "3 2 1 4 5\n"}]',
    '[{"input": "5 2\n1 2 3 4 5\n", "output": "2 1 4 3 5\n"}, {"input": "5 3\n1 2 3 4 5\n", "output": "3 2 1 4 5\n"}, {"input": "0 3\n", "output": "EMPTY\n"}, {"input": "4 1\n10 20 30 40\n", "output": "10 20 30 40\n"}, {"input": "3 5\n-5 0 5\n", "output": "-5 0 5\n"}, {"input": "50 7\n1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 43 44 45 46 47 48 49 50\n", "output": "7 6 5 4 3 2 1 14 13 12 11 10 9 8 21 20 19 18 17 16 15 28 27 26 25 24 23 22 35 34 33 32 31 30 29 42 41 40 39 38 37 36 49 48 47 46 45 44 43 50\n"}]',
    2000,
    256
),
(
    41,
    'Copy List with Random Pointer（随机链表的复制）',
    'Medium',
    '给定一条长度为 `n` 的特殊单链表，其中每个节点除了 `val` 和指向下一个节点的 `next` 指针外，还含有一个随机指针 `random`，可指向链表中任意节点（0-based 下标）或为空（`-1`）。

请对该链表执行**深拷贝**（所有新节点必须独立创建且指针只指向新节点），并按顺序输出新链表中每个节点的 `val` 与其 `random` 所指向的新节点下标（空则为 `-1`）。若 `n = 0`，输出 `EMPTY`。',
    '第一行包含一个整数 `n`（`0 <= n <= 10^5`）。
接下来 `n` 行，第 `i` 行（`0 <= i < n`）包含两个整数 `val randomIdx`（`-10^9 <= val <= 10^9`，`-1 <= randomIdx < n`）。',
    '若 `n = 0`，输出 `EMPTY`。
否则输出 `n` 行，第 `i` 行输出两个整数 `val randomIdx`，表示深拷贝链表第 `i` 个节点的值及其 `random` 指针对应的新节点下标（空为 `-1`）。',
    '[{"input": "5\n7 -1\n13 0\n11 4\n10 2\n1 0\n", "output": "7 -1\n13 0\n11 4\n10 2\n1 0\n"}, {"input": "2\n1 1\n2 1\n", "output": "1 1\n2 1\n"}]',
    '[{"input": "5\n7 -1\n13 0\n11 4\n10 2\n1 0\n", "output": "7 -1\n13 0\n11 4\n10 2\n1 0\n"}, {"input": "2\n1 1\n2 1\n", "output": "1 1\n2 1\n"}, {"input": "0\n", "output": "EMPTY\n"}, {"input": "1\n-42 0\n", "output": "-42 0\n"}, {"input": "4\n5 3\n5 3\n5 -1\n5 0\n", "output": "5 3\n5 3\n5 -1\n5 0\n"}, {"input": "20\n-10 -1\n-9 10\n-8 17\n-7 4\n-6 -1\n-5 18\n-4 5\n-3 12\n-2 -1\n-1 6\n0 13\n1 0\n2 -1\n3 14\n4 1\n5 8\n6 -1\n7 2\n8 9\n9 16\n", "output": "-10 -1\n-9 10\n-8 17\n-7 4\n-6 -1\n-5 18\n-4 5\n-3 12\n-2 -1\n-1 6\n0 13\n1 0\n2 -1\n3 14\n4 1\n5 8\n6 -1\n7 2\n8 9\n9 16\n"}]',
    2000,
    256
),
(
    42,
    'Sort List（排序链表）',
    'Medium',
    '给定一条包含 `n` 个整数节点的单链表，请将其按升序排列并输出排序后的节点值。若 `n = 0`，输出 `EMPTY`。要求时间复杂度为 `O(n log n)`。',
    '第一行包含一个整数 `n`（`0 <= n <= 10^5`）。
若 `n > 0`，第二行包含 `n` 个以空格分隔的整数（`-10^9 <= a_i <= 10^9`）。',
    '输出一行：升序排列后的节点值（以单个空格分隔）；若为空，输出 `EMPTY`。',
    '[{"input": "4\n4 2 1 3\n", "output": "1 2 3 4\n"}, {"input": "5\n-1 5 3 4 0\n", "output": "-1 0 3 4 5\n"}]',
    '[{"input": "4\n4 2 1 3\n", "output": "1 2 3 4\n"}, {"input": "5\n-1 5 3 4 0\n", "output": "-1 0 3 4 5\n"}, {"input": "0\n", "output": "EMPTY\n"}, {"input": "1\n7\n", "output": "7\n"}, {"input": "8\n1000000000 -1000000000 0 -5 -5 42 42 -1000000000\n", "output": "-1000000000 -1000000000 -5 -5 0 42 42 1000000000\n"}, {"input": "100\n-37 0 37 -26 11 48 -15 22 -41 -4 33 -30 7 44 -19 18 -45 -8 29 -34 3 40 -23 14 -49 -12 25 -38 -1 36 -27 10 47 -16 21 -42 -5 32 -31 6 43 -20 17 -46 -9 28 -35 2 39 -24 13 -50 -13 24 -39 -2 35 -28 9 46 -17 20 -43 -6 31 -32 5 42 -21 16 -47 -10 27 -36 1 38 -25 12 49 -14 23 -40 -3 34 -29 8 45 -18 19 -44 -7 30 -33 4 41 -22 15 -48 -11 26\n", "output": "-50 -49 -48 -47 -46 -45 -44 -43 -42 -41 -40 -39 -38 -37 -36 -35 -34 -33 -32 -31 -30 -29 -28 -27 -26 -25 -24 -23 -22 -21 -20 -19 -18 -17 -16 -15 -14 -13 -12 -11 -10 -9 -8 -7 -6 -5 -4 -3 -2 -1 0 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 43 44 45 46 47 48 49\n"}]',
    2000,
    256
),
(
    43,
    'Merge k Sorted Lists（合并 K 个升序链表）',
    'Hard',
    '给定 `k` 条按非降序排列的单链表，请将它们合并为一条升序单链表并输出全部节点值。若所有链表均为空（或 `k = 0`），请输出 `EMPTY`。',
    '第一行包含一个整数 `k`（`0 <= k <= 10^4`）。
接下来 `k` 行，每行先给出一个整数 `len_i`（`len_i >= 0`），随后紧跟 `len_i` 个非降序整数（若 `len_i = 0`，该行仅含 `0`）。
所有链表节点总数不超过 `10^5`，节点值满足 `-10^9 <= val <= 10^9`。',
    '输出一行：合并后的非降序节点值（以单个空格分隔）；若为空，输出 `EMPTY`。',
    '[{"input": "3\n3 1 4 5\n3 1 3 4\n2 2 6\n", "output": "1 1 2 3 4 4 5 6\n"}, {"input": "2\n0\n0\n", "output": "EMPTY\n"}]',
    '[{"input": "3\n3 1 4 5\n3 1 3 4\n2 2 6\n", "output": "1 1 2 3 4 4 5 6\n"}, {"input": "2\n0\n0\n", "output": "EMPTY\n"}, {"input": "0\n", "output": "EMPTY\n"}, {"input": "1\n4 -10 -5 0 5\n", "output": "-10 -5 0 5\n"}, {"input": "5\n0\n3 -3 -3 10\n0\n4 -100 -3 2 2\n1 0\n", "output": "-100 -3 -3 -3 0 2 2 10\n"}, {"input": "10\n8 -40 -33 -26 -19 -12 -5 2 9\n8 -29 -22 -15 -8 -1 6 13 20\n8 -18 -11 -4 3 10 17 24 31\n8 -38 -7 0 7 14 21 28 35\n8 -34 -27 4 11 18 25 32 39\n8 -37 -30 -23 -16 15 22 29 36\n8 -40 -33 -26 -19 -12 -5 26 33\n8 -36 -29 -22 -15 -8 -1 6 37\n8 -32 -25 -18 -11 -4 3 10 17\n8 -21 -14 -7 0 7 14 21 28\n", "output": "-40 -40 -38 -37 -36 -34 -33 -33 -32 -30 -29 -29 -27 -26 -26 -25 -23 -22 -22 -21 -19 -19 -18 -18 -16 -15 -15 -14 -12 -12 -11 -11 -8 -8 -7 -7 -5 -5 -4 -4 -1 -1 0 0 2 3 3 4 6 6 7 7 9 10 10 11 13 14 14 15 17 17 18 20 21 21 22 24 25 26 28 28 29 31 32 33 35 36 37 39\n"}]',
    2000,
    256
),
(
    44,
    'LRU Cache（LRU 缓存）',
    'Medium',
    '请设计并实现一个满足**最近最少使用（LRU）**淘汰策略的缓存结构，容量为正整数 `cap`。
支持以下两种操作，要求平均时间复杂度均为 `O(1)`：
- `PUT key val`：若键 `key` 已存在，更新其值为 `val` 并标记为最近使用；否则插入键值对。若插入后数量超过 `cap`，淘汰最久未使用的键。
- `GET key`：若键 `key` 存在，将其标记为最近使用并输出对应值；否则输出 `-1`。',
    '第一行包含两个整数 `cap Q`（`1 <= cap <= 10^4`，`1 <= Q <= 10^5`）。
接下来 `Q` 行，每行是一条指令：`PUT key val` 或 `GET key`（`-10^9 <= key, val <= 10^9`）。',
    '对于每条 `GET` 操作，按顺序输出一行整数（对应值或 `-1`）。
若输入中没有任何 `GET` 操作，输出 `EMPTY`。',
    '[{"input": "2 9\nPUT 1 1\nPUT 2 2\nGET 1\nPUT 3 3\nGET 2\nPUT 4 4\nGET 1\nGET 3\nGET 4\n", "output": "1\n-1\n-1\n3\n4\n"}, {"input": "1 5\nPUT 2 10\nGET 2\nPUT 3 20\nGET 2\nGET 3\n", "output": "10\n-1\n20\n"}]',
    '[{"input": "2 9\nPUT 1 1\nPUT 2 2\nGET 1\nPUT 3 3\nGET 2\nPUT 4 4\nGET 1\nGET 3\nGET 4\n", "output": "1\n-1\n-1\n3\n4\n"}, {"input": "1 5\nPUT 2 10\nGET 2\nPUT 3 20\nGET 2\nGET 3\n", "output": "10\n-1\n20\n"}, {"input": "2 7\nPUT 1 10\nPUT 2 20\nPUT 1 100\nPUT 3 30\nGET 2\nGET 1\nGET 3\n", "output": "-1\n100\n30\n"}, {"input": "2 2\nPUT 5 5\nPUT 6 6\n", "output": "EMPTY\n"}, {"input": "2 6\nGET -1\nPUT -1 -1000000000\nPUT -2 1000000000\nGET -1\nPUT -3 0\nGET -2\n", "output": "-1\n-1000000000\n-1\n"}, {"input": "3 14\nPUT 1 10\nPUT 2 20\nPUT 3 30\nGET 1\nPUT 4 40\nGET 2\nGET 3\nPUT 5 50\nGET 1\nGET 4\nPUT 3 300\nPUT 6 60\nGET 5\nGET 3\n", "output": "10\n-1\n30\n-1\n40\n-1\n300\n"}]',
    2000,
    256
),
(
    45,
    'Binary Tree Inorder Traversal（二叉树的中序遍历）',
    'Easy',
    '给定一棵二叉树，按层序遍历格式输入节点信息，返回该二叉树的**中序遍历**（左子树 → 根节点 → 右子树）序列。

若二叉树为空，输出 `EMPTY`。',
    '一行包含若干个以空格分隔的字符串标记（token），表示二叉树的层序遍历结果，其中 `null` 表示对应的子节点为空（空树输入为单个 `null` 或空行）。',
    '一行输出中序遍历得到的节点值，相邻数值之间用一个空格分隔；若树为空，输出 `EMPTY`。',
    '[{"input": "1 null 2 3\n", "output": "1 3 2\n"}, {"input": "4 2 6 1 3 5 7\n", "output": "1 2 3 4 5 6 7\n"}]',
    '[{"input": "1 null 2 3\n", "output": "1 3 2\n"}, {"input": "4 2 6 1 3 5 7\n", "output": "1 2 3 4 5 6 7\n"}, {"input": "null\n", "output": "EMPTY\n"}, {"input": "1\n", "output": "1\n"}, {"input": "-10 -20 -5 null -15 null 0\n", "output": "-20 -15 -10 -5 0\n"}, {"input": "5 3 8 2 4 7 9 1 null null null 6 null null 10\n", "output": "1 2 3 4 5 6 7 8 9 10\n"}]',
    2000,
    256
),
(
    46,
    'Maximum Depth of Binary Tree（二叉树的最大深度）',
    'Easy',
    '给定一棵二叉树，求它的最大深度。

二叉树的最大深度是指从根节点到最远叶子节点的最长路径上的节点总数。空树的深度为 `0`。',
    '一行包含若干个以空格分隔的标记，表示二叉树的层序遍历结果，`null` 表示空子节点（空树输入为单个 `null` 或空行）。',
    '输出一个整数，表示二叉树的最大深度。',
    '[{"input": "3 9 20 null null 15 7\n", "output": "3\n"}, {"input": "1 null 2\n", "output": "2\n"}]',
    '[{"input": "3 9 20 null null 15 7\n", "output": "3\n"}, {"input": "1 null 2\n", "output": "2\n"}, {"input": "null\n", "output": "0\n"}, {"input": "42\n", "output": "1\n"}, {"input": "1 2 null 3 null 4 null 5\n", "output": "5\n"}, {"input": "-1 0 1 2 null null 3 4 null null 5 6\n", "output": "5\n"}]',
    2000,
    256
),
(
    47,
    'Invert Binary Tree（翻转二叉树）',
    'Easy',
    '给定一棵二叉树，将每个节点的左、右子树原地互换，并输出翻转后的二叉树层序遍历序列。

输出时需去除末尾多余的 `null` 标记；若树为空，输出 `EMPTY`。',
    '一行包含若干个以空格分隔的标记，表示二叉树的层序遍历结果，`null` 表示空子节点（空树输入为单个 `null` 或空行）。',
    '一行输出翻转后二叉树的层序遍历标记（以空格分隔，去除末尾多余的 `null`）；若树为空，输出 `EMPTY`。',
    '[{"input": "4 2 7 1 3 6 9\n", "output": "4 7 2 9 6 3 1\n"}, {"input": "2 1 3\n", "output": "2 3 1\n"}]',
    '[{"input": "4 2 7 1 3 6 9\n", "output": "4 7 2 9 6 3 1\n"}, {"input": "2 1 3\n", "output": "2 3 1\n"}, {"input": "null\n", "output": "EMPTY\n"}, {"input": "7\n", "output": "7\n"}, {"input": "1 2\n", "output": "1 null 2\n"}, {"input": "1 2 3 null 4 5 null 6\n", "output": "1 3 2 null 5 4 null null null null 6\n"}]',
    2000,
    256
),
(
    48,
    'Symmetric Tree（对称二叉树）',
    'Easy',
    '给定一棵二叉树，判断它是否围绕根节点轴对称（即左子树与右子树互为镜像）。空树视为对称。',
    '一行包含若干个以空格分隔的标记，表示二叉树的层序遍历结果，`null` 表示空子节点（空树输入为单个 `null` 或空行）。',
    '如果二叉树是对称的，输出 `true`；否则输出 `false`。',
    '[{"input": "1 2 2 3 4 4 3\n", "output": "true\n"}, {"input": "1 2 2 null 3 null 3\n", "output": "false\n"}]',
    '[{"input": "1 2 2 3 4 4 3\n", "output": "true\n"}, {"input": "1 2 2 null 3 null 3\n", "output": "false\n"}, {"input": "null\n", "output": "true\n"}, {"input": "1\n", "output": "true\n"}, {"input": "1 2 2 3 4 3 4\n", "output": "false\n"}, {"input": "0 -1 -1 2 null null 2 3 4 4 3\n", "output": "true\n"}]',
    2000,
    256
),
(
    49,
    'Diameter of Binary Tree（二叉树的直径）',
    'Easy',
    '给定一棵二叉树，计算它的直径长度。

二叉树的直径是指树中任意两个节点之间最长路径的长度（按经过的**边数**计算）。这条路径可能经过根节点，也可能不经过根节点。空树或单节点树的直径为 `0`。',
    '一行包含若干个以空格分隔的标记，表示二叉树的层序遍历结果，`null` 表示空子节点（空树输入为单个 `null` 或空行）。',
    '输出一个整数，表示二叉树的直径（边数）。',
    '[{"input": "1 2 3 4 5\n", "output": "3\n"}, {"input": "1 2\n", "output": "1\n"}]',
    '[{"input": "1 2 3 4 5\n", "output": "3\n"}, {"input": "1 2\n", "output": "1\n"}, {"input": "null\n", "output": "0\n"}, {"input": "10\n", "output": "0\n"}, {"input": "1 2 null 3 4 5 null null 6 7 null null 8\n", "output": "6\n"}, {"input": "1 2 null 3 null 4 null 5 null 6\n", "output": "5\n"}]',
    2000,
    256
),
(
    50,
    'Binary Tree Level Order Traversal（二叉树的层序遍历）',
    'Medium',
    '给定一棵二叉树，按从上到下、每层从左到右的顺序输出所有节点的值。

每一层单独占一行；若二叉树为空，输出 `EMPTY`。',
    '一行包含若干个以空格分隔的标记，表示二叉树的层序遍历结果，`null` 表示空子节点（空树输入为单个 `null` 或空行）。',
    '每行输出一层的节点值，同一层的数值之间用一个空格分隔；若树为空，输出 `EMPTY`。',
    '[{"input": "3 9 20 null null 15 7\n", "output": "3\n9 20\n15 7\n"}, {"input": "1\n", "output": "1\n"}]',
    '[{"input": "3 9 20 null null 15 7\n", "output": "3\n9 20\n15 7\n"}, {"input": "1\n", "output": "1\n"}, {"input": "null\n", "output": "EMPTY\n"}, {"input": "-1 null -2 null -3 null -4\n", "output": "-1\n-2\n-3\n-4\n"}, {"input": "1 2 3 null 4 null 5 6 null null 7\n", "output": "1\n2 3\n4 5\n6 7\n"}, {"input": "5 5 5 1 2 2 1\n", "output": "5\n5 5\n1 2 2 1\n"}]',
    2000,
    256
),
(
    51,
    'Convert Sorted Array to Binary Search Tree（将有序数组转换为二叉搜索树）',
    'Easy',
    '给定一个按严格升序排列的整数数组 `nums`，将其转换为一棵**高度平衡**的二叉搜索树（BST）。

为了保证输出唯一，规定每次构造区间 `[l, r]` 对应的子树时，统一选择**左中点** `mid = (l + r) // 2` 作为根节点，然后递归构造左子树 `[l, mid - 1]` 和右子树 `[mid + 1, r]`。

请输出构造出的二叉搜索树的**前序遍历**序列；若数组为空，输出 `EMPTY`。',
    '第一行输入一个整数 `n`（`0 <= n <= 10^5`），表示数组长度。
若 `n > 0`，第二行输入 `n` 个以空格分隔的严格升序整数。',
    '一行输出构造出的平衡 BST 的前序遍历节点值（以空格分隔）；若 `n == 0`，输出 `EMPTY`。',
    '[{"input": "5\n-10 -3 0 5 9\n", "output": "0 -10 -3 5 9\n"}, {"input": "2\n1 3\n", "output": "1 3\n"}]',
    '[{"input": "5\n-10 -3 0 5 9\n", "output": "0 -10 -3 5 9\n"}, {"input": "2\n1 3\n", "output": "1 3\n"}, {"input": "0\n", "output": "EMPTY\n"}, {"input": "1\n42\n", "output": "42\n"}, {"input": "4\n-5 -2 0 7\n", "output": "-2 -5 0 7\n"}, {"input": "9\n-100 -50 -20 -1 0 1 20 50 100\n", "output": "0 -50 -100 -20 -1 20 1 50 100\n"}]',
    2000,
    256
),
(
    52,
    'Validate Binary Search Tree（验证二叉搜索树）',
    'Medium',
    '给定一棵二叉树，判断它是否是一棵有效的二叉搜索树（BST）。

有效 BST 的定义：
- 节点左子树中**所有**节点的值都**严格小于**当前节点的值；
- 节点右子树中**所有**节点的值都**严格大于**当前节点的值；
- 左、右子树本身也必须是有效的 BST。

空树视为有效的 BST。',
    '一行包含若干个以空格分隔的标记，表示二叉树的层序遍历结果，`null` 表示空子节点（空树输入为单个 `null` 或空行）。',
    '若为有效 BST 输出 `true`，否则输出 `false`。',
    '[{"input": "2 1 3\n", "output": "true\n"}, {"input": "5 1 4 null null 3 6\n", "output": "false\n"}]',
    '[{"input": "2 1 3\n", "output": "true\n"}, {"input": "5 1 4 null null 3 6\n", "output": "false\n"}, {"input": "0 -2147483648 2147483647\n", "output": "true\n"}, {"input": "2 2 2\n", "output": "false\n"}, {"input": "10 5 15 null null 6 20\n", "output": "false\n"}, {"input": "null\n", "output": "true\n"}]',
    2000,
    256
),
(
    53,
    'Kth Smallest Element in a BST（二叉搜索树中第 K 小的元素）',
    'Medium',
    '给定一棵有效的二叉搜索树（BST）以及一个正整数 `k`（从 `1` 开始计数），请找出该二叉搜索树中第 `k` 小的元素值。',
    '第一行输入一个整数 `k`（`1 <= k <= 节点总数`）。
第二行包含若干个以空格分隔的标记，表示该 BST 的层序遍历结果，`null` 表示空子节点。',
    '输出一个整数，表示第 `k` 小的节点值。',
    '[{"input": "1\n3 1 4 null 2\n", "output": "1\n"}, {"input": "3\n5 3 6 2 4 null null 1\n", "output": "3\n"}]',
    '[{"input": "1\n3 1 4 null 2\n", "output": "1\n"}, {"input": "3\n5 3 6 2 4 null null 1\n", "output": "3\n"}, {"input": "1\n42\n", "output": "42\n"}, {"input": "6\n5 3 6 2 4 null null 1\n", "output": "6\n"}, {"input": "4\n-10 null -5 null 0 null 5 null 10\n", "output": "5\n"}, {"input": "7\n50 30 70 20 40 60 80 10 null null null null null null 90\n", "output": "70\n"}]',
    2000,
    256
),
(
    54,
    'Binary Tree Right Side View（二叉树的右视图）',
    'Medium',
    '给定一棵二叉树，想象你站在它的右侧，按照从顶部到底部的顺序，返回你能看到的每一层最右侧节点的值。

若二叉树为空，输出 `EMPTY`。',
    '一行包含若干个以空格分隔的标记，表示二叉树的层序遍历结果，`null` 表示空子节点（空树输入为单个 `null` 或空行）。',
    '一行输出右视图看到的节点值，相邻数值之间用一个空格分隔；若树为空，输出 `EMPTY`。',
    '[{"input": "1 2 3 null 5 null 4\n", "output": "1 3 4\n"}, {"input": "1 null 3\n", "output": "1 3\n"}]',
    '[{"input": "1 2 3 null 5 null 4\n", "output": "1 3 4\n"}, {"input": "1 null 3\n", "output": "1 3\n"}, {"input": "null\n", "output": "EMPTY\n"}, {"input": "7\n", "output": "7\n"}, {"input": "1 2 3 4 null null null 5\n", "output": "1 3 4 5\n"}, {"input": "-1 -2 -3 4 -5 6 null null null -7 null null null 8\n", "output": "-1 -3 6 -7 8\n"}]',
    2000,
    256
),
(
    55,
    'Flatten Binary Tree to Linked List（二叉树展开为链表）',
    'Medium',
    '给定一棵二叉树，请将其原地展开为一个只使用右指针 `right` 连接的单链表（所有节点的 `left` 指针置空），链表中的节点顺序与该二叉树的**前序遍历**顺序一致。

请沿着展开后的 `right` 指针依次输出所有节点的值；若树为空，输出 `EMPTY`。',
    '一行包含若干个以空格分隔的标记，表示二叉树的层序遍历结果，`null` 表示空子节点（空树输入为单个 `null` 或空行）。',
    '一行输出展开后的链表节点值，相邻数值之间用一个空格分隔；若树为空，输出 `EMPTY`。',
    '[{"input": "1 2 5 3 4 null 6\n", "output": "1 2 3 4 5 6\n"}, {"input": "null\n", "output": "EMPTY\n"}]',
    '[{"input": "1 2 5 3 4 null 6\n", "output": "1 2 3 4 5 6\n"}, {"input": "null\n", "output": "EMPTY\n"}, {"input": "0\n", "output": "0\n"}, {"input": "1 null 2 null 3 null 4\n", "output": "1 2 3 4\n"}, {"input": "1 2 null 3 null 4\n", "output": "1 2 3 4\n"}, {"input": "-1 2 -3 4 -5 null 6 -7\n", "output": "-1 2 4 -7 -5 -3 6\n"}]',
    2000,
    256
),
(
    56,
    'Construct Binary Tree from Preorder and Inorder Traversal（从前序与中序遍历序列构造二叉树）',
    'Medium',
    '给定一棵无重复元素二叉树的**前序遍历**序列 `preorder` 和**中序遍历**序列 `inorder`，请还原这棵二叉树，并输出它的**后序遍历**序列。

若树为空（`n == 0`），输出 `EMPTY`。',
    '第一行输入一个整数 `n`（`0 <= n <= 10^5`），表示节点个数。
若 `n > 0`：
- 第二行输入 `n` 个以空格分隔的互不相同整数，表示前序遍历序列；
- 第三行输入 `n` 个以空格分隔的整数，表示中序遍历序列。',
    '一行输出还原后的二叉树的后序遍历节点值（以空格分隔）；若 `n == 0`，输出 `EMPTY`。',
    '[{"input": "5\n3 9 20 15 7\n9 3 15 20 7\n", "output": "9 15 7 20 3\n"}, {"input": "1\n-1\n-1\n", "output": "-1\n"}]',
    '[{"input": "5\n3 9 20 15 7\n9 3 15 20 7\n", "output": "9 15 7 20 3\n"}, {"input": "1\n-1\n-1\n", "output": "-1\n"}, {"input": "0\n", "output": "EMPTY\n"}, {"input": "4\n1 2 3 4\n4 3 2 1\n", "output": "4 3 2 1\n"}, {"input": "4\n1 2 3 4\n1 2 3 4\n", "output": "4 3 2 1\n"}, {"input": "7\n10 5 2 7 6 15 20\n2 5 6 7 10 15 20\n", "output": "2 6 7 5 20 15 10\n"}]',
    2000,
    256
),
(
    57,
    'Path Sum III（路径总和 III）',
    'Medium',
    '给定一棵二叉树和一个整数 `target`，请统计树中**节点值之和等于 `target`** 的路径数量。

路径不需要从根节点开始，也不需要在叶子节点结束，但方向必须向下（只能从父节点走到子节点）。',
    '第一行输入一个整数 `target`。
第二行包含若干个以空格分隔的标记，表示二叉树的层序遍历结果，`null` 表示空子节点（空树输入为单个 `null` 或空行）。',
    '输出一个整数，表示满足条件的向下路径总数。',
    '[{"input": "8\n10 5 -3 3 2 null 11 3 -2 null 1\n", "output": "3\n"}, {"input": "22\n5 4 8 11 null 13 4 7 2 null null 5 1\n", "output": "3\n"}]',
    '[{"input": "8\n10 5 -3 3 2 null 11 3 -2 null 1\n", "output": "3\n"}, {"input": "22\n5 4 8 11 null 13 4 7 2 null null 5 1\n", "output": "3\n"}, {"input": "0\nnull\n", "output": "0\n"}, {"input": "0\n0 0 0\n", "output": "5\n"}, {"input": "0\n1000000000 1000000000 null 294967296 null 1000000000 null 1000000000 null 1000000000\n", "output": "0\n"}, {"input": "-1\n1 -2 -3 1 3 -2 null -1\n", "output": "4\n"}]',
    2000,
    256
),
(
    58,
    'Lowest Common Ancestor of a Binary Tree（二叉树的最近公共祖先）',
    'Medium',
    '给定一棵所有节点值互不相同的二叉树，以及两个存在于树中的节点值 `p` 和 `q`，请找出这两个节点的**最近公共祖先**（LCA）节点的值。

说明：一个节点可以是它自身的祖先。',
    '第一行输入两个互不相同的整数 `p` 和 `q`。
第二行包含若干个以空格分隔的标记，表示二叉树的层序遍历结果，`null` 表示空子节点（所有节点值互不相同，且保证 `p`、`q` 均在树中）。',
    '输出一个整数，表示最近公共祖先节点的值。',
    '[{"input": "5 1\n3 5 1 6 2 0 8 null null 7 4\n", "output": "3\n"}, {"input": "5 4\n3 5 1 6 2 0 8 null null 7 4\n", "output": "5\n"}]',
    '[{"input": "5 1\n3 5 1 6 2 0 8 null null 7 4\n", "output": "3\n"}, {"input": "5 4\n3 5 1 6 2 0 8 null null 7 4\n", "output": "5\n"}, {"input": "1 2\n1 2\n", "output": "1\n"}, {"input": "7 8\n3 5 1 6 2 0 8 null null 7 4\n", "output": "3\n"}, {"input": "-7 -4\n-1 -2 -3 -6 -4 0 8 null null -7 -5\n", "output": "-4\n"}, {"input": "3 5\n1 2 null 3 null 4 null 5\n", "output": "3\n"}]',
    2000,
    256
),
(
    59,
    'Binary Tree Maximum Path Sum（二叉树中的最大路径和）',
    'Hard',
    '给定一棵非空二叉树，树中节点的值可能为正数、负数或零。

这里的**路径**是指树中由相邻节点组成的任意非空序列，每个节点最多出现一次；路径不必经过根节点。

请找出所有可能路径中的最大节点值之和。',
    '一行包含若干个以空格分隔的标记，表示非空二叉树的层序遍历结果，`null` 表示空子节点。',
    '输出一个整数，表示最大路径和。',
    '[{"input": "1 2 3\n", "output": "6\n"}, {"input": "-10 9 20 null null 15 7\n", "output": "42\n"}]',
    '[{"input": "1 2 3\n", "output": "6\n"}, {"input": "-10 9 20 null null 15 7\n", "output": "42\n"}, {"input": "-3\n", "output": "-3\n"}, {"input": "-10 -5 -20 -1 -2 -3 -4\n", "output": "-1\n"}, {"input": "5 4 8 11 null 13 4 7 2 null null null 1\n", "output": "48\n"}, {"input": "-100 10 2 5 6\n", "output": "21\n"}]',
    2000,
    256
),
(
    60,
    'Number of Islands（岛屿数量）',
    'Medium',
    '给定一个由字符 `''0''`（水域）和 `''1''`（陆地）组成的 `R × C` 二维网格。若两块陆地在上下左右四个方向之一相邻，则视为连通。请统计网格中独立岛屿（即陆地连通分量）的总数。网格四周边界外均视为水域。',
    '第一行包含两个整数 `R` 和 `C`（`0 <= R, C <= 500`），分别表示网格的行数和列数。
接下来 `R` 行，每行包含一个长度为 `C`、仅由 `''0''` 和 `''1''` 组成的字符串（无空格分隔）。',
    '输出一个整数，表示岛屿的数量。',
    '[{"input": "4 5\n11110\n11010\n11000\n00000\n", "output": "1\n"}, {"input": "4 5\n11000\n11000\n00100\n00011\n", "output": "3\n"}]',
    '[{"input": "4 5\n11110\n11010\n11000\n00000\n", "output": "1\n"}, {"input": "4 5\n11000\n11000\n00100\n00011\n", "output": "3\n"}, {"input": "1 1\n1\n", "output": "1\n"}, {"input": "1 1\n0\n", "output": "0\n"}, {"input": "3 3\n101\n010\n101\n", "output": "5\n"}, {"input": "5 6\n111001\n101011\n100000\n011010\n110011\n", "output": "4\n"}]',
    2000,
    256
),
(
    61,
    'Rotting Oranges（腐烂的橘子）',
    'Medium',
    '给定一个 `R × C` 的整数网格，每个单元格有以下三种状态：
- `0`：空格；
- `1`：新鲜橘子；
- `2`：腐烂橘子。

每过 1 分钟，任何与腐烂橘子在上下左右四方向相邻的新鲜橘子都会腐烂。请计算网格中不再存在新鲜橘子所需的最少分钟数；如果永远不可能全部腐烂，则输出 `-1`。',
    '第一行包含两个整数 `R` 和 `C`（`1 <= R, C <= 500`）。
接下来 `R` 行，每行包含 `C` 个以空格分隔的整数（`0`、`1` 或 `2`）。',
    '输出一个整数，表示最少分钟数；若无法使全部新鲜橘子腐烂，输出 `-1`。',
    '[{"input": "3 3\n2 1 1\n1 1 0\n0 1 1\n", "output": "4\n"}, {"input": "3 3\n2 1 1\n0 1 1\n1 0 1\n", "output": "-1\n"}]',
    '[{"input": "3 3\n2 1 1\n1 1 0\n0 1 1\n", "output": "4\n"}, {"input": "3 3\n2 1 1\n0 1 1\n1 0 1\n", "output": "-1\n"}, {"input": "1 2\n0 2\n", "output": "0\n"}, {"input": "1 1\n0\n", "output": "0\n"}, {"input": "1 1\n1\n", "output": "-1\n"}, {"input": "3 4\n2 1 1 0\n1 0 1 1\n0 1 1 2\n", "output": "2\n"}]',
    2000,
    256
),
(
    62,
    'Course Schedule（课程表）',
    'Medium',
    '共有 `N` 门课程，编号为 `0` 到 `N - 1`。同时给出 `M` 条先修关系，每条关系由二元组 `(a, b)` 表示：在学习课程 `a` 之前，必须先完成课程 `b`（即存在有向边 `b -> a`）。
请判断是否可以修完所有课程。',
    '第一行包含两个整数 `N` 和 `M`（`1 <= N <= 100000`，`0 <= M <= 200000`）。
接下来 `M` 行，每行包含两个整数 `a` 和 `b`（`0 <= a, b < N`），表示学习 `a` 前须先完成 `b`。',
    '若能修完所有课程输出 `true`，否则输出 `false`。',
    '[{"input": "2 1\n1 0\n", "output": "true\n"}, {"input": "2 2\n1 0\n0 1\n", "output": "false\n"}]',
    '[{"input": "2 1\n1 0\n", "output": "true\n"}, {"input": "2 2\n1 0\n0 1\n", "output": "false\n"}, {"input": "1 0\n", "output": "true\n"}, {"input": "1 1\n0 0\n", "output": "false\n"}, {"input": "5 5\n1 0\n2 0\n3 1\n3 2\n4 3\n", "output": "true\n"}, {"input": "6 6\n1 0\n2 1\n3 2\n1 3\n4 0\n5 4\n", "output": "false\n"}]',
    2000,
    256
),
(
    63,
    'Implement Trie (Prefix Tree)（实现 Trie 前缀树）',
    'Medium',
    '请实现一个支持小写英文字母的前缀树（Trie），支持以下三种操作：
- `INSERT w`：向 Trie 中插入字符串 `w`；
- `SEARCH w`：查询完整字符串 `w` 是否存在于 Trie 中；
- `STARTSWITH p`：查询 Trie 中是否存在以 `p` 为前缀的字符串。',
    '第一行包含一个正整数 `Q`（`1 <= Q <= 50000`），表示操作次数。
接下来 `Q` 行，每行是 `INSERT w`、`SEARCH w` 或 `STARTSWITH p` 之一，其中 `w` 与 `p` 为非空小写英文字母字符串，所有字符串总长度不超过 `200000`。
保证至少包含一次 `SEARCH` 或 `STARTSWITH` 查询。',
    '按操作顺序，对每次 `SEARCH` 和 `STARTSWITH` 操作各输出一行 `true` 或 `false`。',
    '[{"input": "6\nINSERT apple\nSEARCH apple\nSEARCH app\nSTARTSWITH app\nINSERT app\nSEARCH app\n", "output": "true\nfalse\ntrue\ntrue\n"}, {"input": "4\nSEARCH a\nSTARTSWITH a\nINSERT abc\nSTARTSWITH ab\n", "output": "false\nfalse\ntrue\n"}]',
    '[{"input": "6\nINSERT apple\nSEARCH apple\nSEARCH app\nSTARTSWITH app\nINSERT app\nSEARCH app\n", "output": "true\nfalse\ntrue\ntrue\n"}, {"input": "4\nSEARCH a\nSTARTSWITH a\nINSERT abc\nSTARTSWITH ab\n", "output": "false\nfalse\ntrue\n"}, {"input": "3\nINSERT a\nSEARCH a\nSTARTSWITH a\n", "output": "true\ntrue\n"}, {"input": "6\nINSERT banana\nINSERT band\nINSERT bandage\nSEARCH ban\nSTARTSWITH band\nSEARCH bandage\n", "output": "false\ntrue\ntrue\n"}, {"input": "5\nINSERT hello\nINSERT hello\nSEARCH hell\nSEARCH helloo\nSEARCH hello\n", "output": "false\nfalse\ntrue\n"}, {"input": "7\nINSERT code\nINSERT coder\nINSERT coding\nSTARTSWITH cod\nSEARCH code\nSEARCH codes\nSTARTSWITH z\n", "output": "true\ntrue\nfalse\nfalse\n"}]',
    2000,
    256
),
(
    64,
    'Permutations（全排列）',
    'Medium',
    '给定一个包含 `n` 个互不相同整数的序列，请按数值字典序升序输出它的所有全排列。',
    '第一行包含一个整数 `n`（`1 <= n <= 8`）。
第二行包含 `n` 个互不相同的整数（范围 `[-1000, 1000]`）。',
    '按字典序升序输出所有全排列，每行一个排列，行内整数之间以单个空格分隔。',
    '[{"input": "3\n1 2 3\n", "output": "1 2 3\n1 3 2\n2 1 3\n2 3 1\n3 1 2\n3 2 1\n"}, {"input": "2\n1 0\n", "output": "0 1\n1 0\n"}]',
    '[{"input": "3\n1 2 3\n", "output": "1 2 3\n1 3 2\n2 1 3\n2 3 1\n3 1 2\n3 2 1\n"}, {"input": "2\n1 0\n", "output": "0 1\n1 0\n"}, {"input": "1\n42\n", "output": "42\n"}, {"input": "3\n5 -2 0\n", "output": "-2 0 5\n-2 5 0\n0 -2 5\n0 5 -2\n5 -2 0\n5 0 -2\n"}, {"input": "4\n4 3 2 1\n", "output": "1 2 3 4\n1 2 4 3\n1 3 2 4\n1 3 4 2\n1 4 2 3\n1 4 3 2\n2 1 3 4\n2 1 4 3\n2 3 1 4\n2 3 4 1\n2 4 1 3\n2 4 3 1\n3 1 2 4\n3 1 4 2\n3 2 1 4\n3 2 4 1\n3 4 1 2\n3 4 2 1\n4 1 2 3\n4 1 3 2\n4 2 1 3\n4 2 3 1\n4 3 1 2\n4 3 2 1\n"}]',
    2000,
    256
),
(
    65,
    'Subsets（子集）',
    'Medium',
    '给定一个包含 `n` 个互不相同整数的集合。请先将元素按升序排列，然后按整数序列的字典序升序输出该集合的所有子集（共 `2^n` 个）。
空集用字符串 `EMPTY` 表示。',
    '第一行包含一个整数 `n`（`0 <= n <= 15`）。
若 `n > 0`，第二行包含 `n` 个互不相同的整数（范围 `[-1000, 1000]`）。',
    '按数值序列字典序升序输出所有子集，每行一个。空集输出 `EMPTY`；非空子集内元素升序排列，以单个空格分隔。',
    '[{"input": "3\n1 2 3\n", "output": "EMPTY\n1\n1 2\n1 2 3\n1 3\n2\n2 3\n3\n"}, {"input": "1\n0\n", "output": "EMPTY\n0\n"}]',
    '[{"input": "3\n1 2 3\n", "output": "EMPTY\n1\n1 2\n1 2 3\n1 3\n2\n2 3\n3\n"}, {"input": "1\n0\n", "output": "EMPTY\n0\n"}, {"input": "0\n", "output": "EMPTY\n"}, {"input": "2\n5 -3\n", "output": "EMPTY\n-3\n-3 5\n5\n"}, {"input": "4\n4 2 1 3\n", "output": "EMPTY\n1\n1 2\n1 2 3\n1 2 3 4\n1 2 4\n1 3\n1 3 4\n1 4\n2\n2 3\n2 3 4\n2 4\n3\n3 4\n4\n"}]',
    2000,
    256
),
(
    66,
    'Letter Combinations of a Phone Number（电话号码的字母组合）',
    'Medium',
    '给定一个仅包含数字 `''2''` 到 `''9''` 的字符串（或标识空输入的 `EMPTY`）。按照传统手机九宫格按键映射（`2:abc, 3:def, 4:ghi, 5:jkl, 6:mno, 7:pqrs, 8:tuv, 9:wxyz`），按字典序升序输出该数字串所能表示的所有字母组合。若输入为 `EMPTY`，输出 `NONE`。',
    '一行一个字符串，仅由字符 `''2''`–`''9''` 组成（长度不超过 `8`），或者为 `EMPTY`。',
    '按字典序升序输出所有组合，每行一个；若输入为 `EMPTY`，输出 `NONE`。',
    '[{"input": "23\n", "output": "ad\nae\naf\nbd\nbe\nbf\ncd\nce\ncf\n"}, {"input": "EMPTY\n", "output": "NONE\n"}]',
    '[{"input": "23\n", "output": "ad\nae\naf\nbd\nbe\nbf\ncd\nce\ncf\n"}, {"input": "EMPTY\n", "output": "NONE\n"}, {"input": "2\n", "output": "a\nb\nc\n"}, {"input": "9\n", "output": "w\nx\ny\nz\n"}, {"input": "79\n", "output": "pw\npx\npy\npz\nqw\nqx\nqy\nqz\nrw\nrx\nry\nrz\nsw\nsx\nsy\nsz\n"}, {"input": "248\n", "output": "agt\nagu\nagv\naht\nahu\nahv\nait\naiu\naiv\nbgt\nbgu\nbgv\nbht\nbhu\nbhv\nbit\nbiu\nbiv\ncgt\ncgu\ncgv\ncht\nchu\nchv\ncit\nciu\nciv\n"}]',
    2000,
    256
),
(
    67,
    'Combination Sum（组合总和）',
    'Medium',
    '给定一个包含 `n` 个互不相同正整数的数组和一个目标正整数 `target`。数组中的每个数都可以被无限制重复选取。
请找出所有元素之和恰好等于 `target` 的不同组合：每个组合内部按升序排列，所有组合之间按字典序升序输出；若不存在任何合法组合，输出 `NONE`。',
    '第一行包含两个整数 `n` 和 `target`（`1 <= n <= 30`，`1 <= target <= 40`）。
第二行包含 `n` 个互不相同的正整数（`1 <= a[i] <= 200`）。',
    '按字典序升序输出所有满足条件的组合，每行一个，行内元素以单个空格分隔；若无解输出 `NONE`。',
    '[{"input": "4 7\n2 3 6 7\n", "output": "2 2 3\n7\n"}, {"input": "3 8\n2 3 5\n", "output": "2 2 2 2\n2 3 3\n3 5\n"}]',
    '[{"input": "4 7\n2 3 6 7\n", "output": "2 2 3\n7\n"}, {"input": "3 8\n2 3 5\n", "output": "2 2 2 2\n2 3 3\n3 5\n"}, {"input": "1 1\n2\n", "output": "NONE\n"}, {"input": "2 5\n4 6\n", "output": "NONE\n"}, {"input": "1 6\n2\n", "output": "2 2 2\n"}, {"input": "4 7\n7 3 1 5\n", "output": "1 1 1 1 1 1 1\n1 1 1 1 3\n1 1 5\n1 3 3\n7\n"}]',
    2000,
    256
),
(
    68,
    'Generate Parentheses（括号生成）',
    'Medium',
    '给定一个正整数 `n`，表示括号对数。请生成并按字典序升序输出所有合法的 `n` 对圆括号组合（按 ASCII 序，`''('' < '')''`）。',
    '一行一个整数 `n`（`1 <= n <= 8`）。',
    '按字典序升序输出所有合法括号序列，每行一个。',
    '[{"input": "3\n", "output": "((()))\n(()())\n(())()\n()(())\n()()()\n"}, {"input": "1\n", "output": "()\n"}]',
    '[{"input": "3\n", "output": "((()))\n(()())\n(())()\n()(())\n()()()\n"}, {"input": "1\n", "output": "()\n"}, {"input": "2\n", "output": "(())\n()()\n"}, {"input": "4\n", "output": "(((())))\n((()()))\n((())())\n((()))()\n(()(()))\n(()()())\n(()())()\n(())(())\n(())()()\n()((()))\n()(()())\n()(())()\n()()(())\n()()()()\n"}, {"input": "5\n", "output": "((((()))))\n(((()())))\n(((())()))\n(((()))())\n(((())))()\n((()(())))\n((()()()))\n((()())())\n((()()))()\n((())(()))\n((())()())\n((())())()\n((()))(())\n((()))()()\n(()((())))\n(()(()()))\n(()(())())\n(()(()))()\n(()()(()))\n(()()()())\n(()()())()\n(()())(())\n(()())()()\n(())((()))\n(())(()())\n(())(())()\n(())()(())\n(())()()()\n()(((())))\n()((()()))\n()((())())\n()((()))()\n()(()(()))\n()(()()())\n()(()())()\n()(())(())\n()(())()()\n()()((()))\n()()(()())\n()()(())()\n()()()(())\n()()()()()\n"}]',
    2000,
    256
),
(
    69,
    'Word Search（单词搜索）',
    'Medium',
    '给定一个 `R × C` 的英文字母网格和一个目标单词 `word`。请判断 `word` 是否可以通过在网格中按上下左右四方向相邻移动拼接而成。同一条路径中，网格的每个单元格最多只能使用一次，字母区分大小写。',
    '第一行包含两个整数 `R` 和 `C`（`1 <= R, C <= 15`）。
接下来 `R` 行，每行包含一个长度为 `C` 的大小写字母字符串（无空格分隔）。
最后一行包含目标单词 `word`（长度 `1 <= |word| <= 20`）。',
    '若能在网格中找到该单词，输出 `true`；否则输出 `false`。',
    '[{"input": "3 4\nABCE\nSFCS\nADEE\nABCCED\n", "output": "true\n"}, {"input": "3 4\nABCE\nSFCS\nADEE\nABCB\n", "output": "false\n"}]',
    '[{"input": "3 4\nABCE\nSFCS\nADEE\nABCCED\n", "output": "true\n"}, {"input": "3 4\nABCE\nSFCS\nADEE\nABCB\n", "output": "false\n"}, {"input": "3 4\nABCE\nSFCS\nADEE\nSEE\n", "output": "true\n"}, {"input": "1 1\na\na\n", "output": "true\n"}, {"input": "1 1\na\nA\n", "output": "false\n"}, {"input": "4 4\naaaa\naaaa\naaaa\naaab\nAAAAAAAAAAAAAAAb\n", "output": "false\n"}]',
    2000,
    256
),
(
    70,
    'Palindrome Partitioning（分割回文串）',
    'Medium',
    '给定一个仅包含小写英文字母的字符串 `s`。请将 `s` 分割成若干个非空回文子串，使得所有子串按顺序拼接等于 `s`。按字符串序列的字典序升序输出所有合法分割方案。',
    '一行一个非空小写英文字母字符串 `s`（`1 <= |s| <= 16`）。',
    '按字典序升序输出所有分割方案，每行一个方案，子串之间以单个空格分隔。',
    '[{"input": "aab\n", "output": "a a b\naa b\n"}, {"input": "a\n", "output": "a\n"}]',
    '[{"input": "aab\n", "output": "a a b\naa b\n"}, {"input": "a\n", "output": "a\n"}, {"input": "aaa\n", "output": "a a a\na aa\naa a\naaa\n"}, {"input": "abc\n", "output": "a b c\n"}, {"input": "abba\n", "output": "a b b a\na bb a\nabba\n"}, {"input": "aaba\n", "output": "a a b a\na aba\naa b a\n"}]',
    2000,
    256
),
(
    71,
    'N-Queens（N 皇后）',
    'Hard',
    '在 `n × n` 的国际象棋棋盘上放置 `n` 个皇后，使得任意两个皇后不能互相攻击（即不能位于同一行、同一列或同一条对角线上）。
请输出解的总数，并按每行皇后的列下标序列 `(c_0, c_1, ..., c_{n-1})` 的字典序升序输出全部棋盘解。用 `''Q''` 表示皇后，`''.''` 表示空位；相邻两个棋盘之间以一行 `---` 分隔。',
    '一行一个整数 `n`（`1 <= n <= 9`）。',
    '第一行输出解的总数 `cnt`。
若 `cnt > 0`，随后按列下标字典序输出所有 `cnt` 个棋盘，每个棋盘占 `n` 行，每行 `n` 个字符（`.` 或 `Q`）；相邻两个棋盘之间输出单独一行 `---`。',
    '[{"input": "4\n", "output": "2\n.Q..\n...Q\nQ...\n..Q.\n---\n..Q.\nQ...\n...Q\n.Q..\n"}, {"input": "1\n", "output": "1\nQ\n"}]',
    '[{"input": "4\n", "output": "2\n.Q..\n...Q\nQ...\n..Q.\n---\n..Q.\nQ...\n...Q\n.Q..\n"}, {"input": "1\n", "output": "1\nQ\n"}, {"input": "2\n", "output": "0\n"}, {"input": "3\n", "output": "0\n"}, {"input": "5\n", "output": "10\nQ....\n..Q..\n....Q\n.Q...\n...Q.\n---\nQ....\n...Q.\n.Q...\n....Q\n..Q..\n---\n.Q...\n...Q.\nQ....\n..Q..\n....Q\n---\n.Q...\n....Q\n..Q..\nQ....\n...Q.\n---\n..Q..\nQ....\n...Q.\n.Q...\n....Q\n---\n..Q..\n....Q\n.Q...\n...Q.\nQ....\n---\n...Q.\nQ....\n..Q..\n....Q\n.Q...\n---\n...Q.\n.Q...\n....Q\n..Q..\nQ....\n---\n....Q\n.Q...\n...Q.\nQ....\n..Q..\n---\n....Q\n..Q..\nQ....\n...Q.\n.Q...\n"}, {"input": "6\n", "output": "4\n.Q....\n...Q..\n.....Q\nQ.....\n..Q...\n....Q.\n---\n..Q...\n.....Q\n.Q....\n....Q.\nQ.....\n...Q..\n---\n...Q..\nQ.....\n....Q.\n.Q....\n.....Q\n..Q...\n---\n....Q.\n..Q...\nQ.....\n.....Q\n...Q..\n.Q....\n"}]',
    2000,
    256
),
(
    72,
    'Search Insert Position（搜索插入位置）',
    'Easy',
    '给定一个严格递增的整数数组和一个目标值 `target`。若 `target` 存在于数组中，返回其 `0`-based 下标；否则返回若按顺序插入后它所在的下标。',
    '第一行包含两个整数 `n` 和 `target`（`0 <= n <= 100000`）。
若 `n > 0`，第二行包含 `n` 个严格递增的整数（范围 `[-10^9, 10^9]`）。',
    '输出一个整数，表示目标值的位置或插入下标。',
    '[{"input": "4 5\n1 3 5 6\n", "output": "2\n"}, {"input": "4 2\n1 3 5 6\n", "output": "1\n"}]',
    '[{"input": "4 5\n1 3 5 6\n", "output": "2\n"}, {"input": "4 2\n1 3 5 6\n", "output": "1\n"}, {"input": "4 7\n1 3 5 6\n", "output": "4\n"}, {"input": "4 0\n1 3 5 6\n", "output": "0\n"}, {"input": "0 10\n", "output": "0\n"}, {"input": "5 -3\n-10 -5 -2 0 7\n", "output": "2\n"}]',
    2000,
    256
),
(
    73,
    'Search a 2D Matrix（搜索二维矩阵）',
    'Medium',
    '给定一个 `R × C` 的整数矩阵，满足以下性质：
- 每一行从左到右按非递减顺序排列；
- 每一行的第一个整数严格大于前一行的最后一个整数。

请判断目标值 `target` 是否存在于该矩阵中。',
    '第一行包含三个整数 `R`、`C` 和 `target`（`1 <= R, C <= 500`）。
接下来 `R` 行，每行包含 `C` 个以空格分隔的整数。',
    '若 `target` 存在于矩阵中输出 `true`，否则输出 `false`。',
    '[{"input": "3 4 3\n1 3 5 7\n10 11 16 20\n23 30 34 60\n", "output": "true\n"}, {"input": "3 4 13\n1 3 5 7\n10 11 16 20\n23 30 34 60\n", "output": "false\n"}]',
    '[{"input": "3 4 3\n1 3 5 7\n10 11 16 20\n23 30 34 60\n", "output": "true\n"}, {"input": "3 4 13\n1 3 5 7\n10 11 16 20\n23 30 34 60\n", "output": "false\n"}, {"input": "1 1 5\n5\n", "output": "true\n"}, {"input": "1 1 4\n5\n", "output": "false\n"}, {"input": "2 3 60\n-10 -5 0\n10 20 60\n", "output": "true\n"}, {"input": "3 3 -20\n-10 -5 0\n1 2 3\n4 5 6\n", "output": "false\n"}]',
    2000,
    256
),
(
    74,
    'Find First and Last Position of Element in Sorted Array（在排序数组中查找元素的第一个和最后一个位置）',
    'Medium',
    '给定一个按非递减顺序排列的整数数组和一个目标值 `target`。请找出 `target` 在数组中的起始下标和结束下标（均为 `0`-based）；若 `target` 不存在，输出 `-1 -1`。',
    '第一行包含两个整数 `n` 和 `target`（`0 <= n <= 100000`）。
若 `n > 0`，第二行包含 `n` 个非递减整数（范围 `[-10^9, 10^9]`）。',
    '输出两个以空格分隔的整数 `first last`；若目标不存在输出 `-1 -1`。',
    '[{"input": "6 8\n5 7 7 8 8 10\n", "output": "3 4\n"}, {"input": "6 6\n5 7 7 8 8 10\n", "output": "-1 -1\n"}]',
    '[{"input": "6 8\n5 7 7 8 8 10\n", "output": "3 4\n"}, {"input": "6 6\n5 7 7 8 8 10\n", "output": "-1 -1\n"}, {"input": "0 0\n", "output": "-1 -1\n"}, {"input": "1 5\n5\n", "output": "0 0\n"}, {"input": "5 2\n2 2 2 2 2\n", "output": "0 4\n"}, {"input": "6 -1\n-5 -1 -1 -1 0 3\n", "output": "1 3\n"}]',
    2000,
    256
),
(
    75,
    'Search in Rotated Sorted Array（搜索旋转排序数组）',
    'Medium',
    '一个原本严格递增的、元素互不相同的数组，在某个未知下标处进行了循环左移（旋转）。
给定旋转后的数组和目标值 `target`，请返回 `target` 在数组中的 `0`-based 下标；若不存在，返回 `-1`。',
    '第一行包含两个整数 `n` 和 `target`（`1 <= n <= 100000`）。
第二行包含 `n` 个互不相同的整数，表示旋转后的数组。',
    '输出一个整数，表示 `target` 的下标；若不存在输出 `-1`。',
    '[{"input": "7 0\n4 5 6 7 0 1 2\n", "output": "4\n"}, {"input": "7 3\n4 5 6 7 0 1 2\n", "output": "-1\n"}]',
    '[{"input": "7 0\n4 5 6 7 0 1 2\n", "output": "4\n"}, {"input": "7 3\n4 5 6 7 0 1 2\n", "output": "-1\n"}, {"input": "1 0\n1\n", "output": "-1\n"}, {"input": "1 1\n1\n", "output": "0\n"}, {"input": "2 1\n3 1\n", "output": "1\n"}, {"input": "6 5\n5 6 7 -3 -1 2\n", "output": "0\n"}]',
    2000,
    256
),
(
    76,
    'Find Minimum in Rotated Sorted Array（寻找旋转排序数组中的最小值）',
    'Medium',
    '一个原本严格递增的、元素互不相同的数组经过了若干次循环旋转（可能旋转 0 次）。请在 `O(log n)` 时间内找出并返回该数组中的最小值。',
    '第一行包含一个正整数 `n`（`1 <= n <= 100000`）。
第二行包含 `n` 个互不相同的整数。',
    '输出一个整数，表示数组中的最小值。',
    '[{"input": "5\n3 4 5 1 2\n", "output": "1\n"}, {"input": "7\n4 5 6 7 0 1 2\n", "output": "0\n"}]',
    '[{"input": "5\n3 4 5 1 2\n", "output": "1\n"}, {"input": "7\n4 5 6 7 0 1 2\n", "output": "0\n"}, {"input": "4\n11 13 15 17\n", "output": "11\n"}, {"input": "1\n-42\n", "output": "-42\n"}, {"input": "2\n2 1\n", "output": "1\n"}, {"input": "6\n10 20 -30 -20 -10 0\n", "output": "-30\n"}]',
    2000,
    256
),
(
    77,
    'Median of Two Sorted Arrays（寻找两个正序数组的中位数）',
    'Hard',
    '给定两个已按非递减顺序排列的整数数组 `A`（长度 `n`）和 `B`（长度 `m`），且 `n + m >= 1`。请找出这两个数组合并后的中位数，并要求时间复杂度达到 `O(log(min(n, m)))`。',
    '第一行包含两个整数 `n` 和 `m`（`0 <= n, m <= 100000`，`n + m >= 1`）。
随后依次给出数组 `A` 的 `n` 个整数和数组 `B` 的 `m` 个整数（以空格或换行分隔；若某数组长度为 `0`，则无对应数字）。',
    '输出中位数，保留 1 位小数（如 `2.0`、`2.5`）。',
    '[{"input": "2 1\n1 3\n2\n", "output": "2.0\n"}, {"input": "2 2\n1 2\n3 4\n", "output": "2.5\n"}]',
    '[{"input": "2 1\n1 3\n2\n", "output": "2.0\n"}, {"input": "2 2\n1 2\n3 4\n", "output": "2.5\n"}, {"input": "0 1\n7\n", "output": "7.0\n"}, {"input": "4 0\n-5 -2 0 10\n", "output": "-1.0\n"}, {"input": "3 3\n1 2 2\n2 2 3\n", "output": "2.0\n"}, {"input": "2 2\n2000000000 2000000000\n2000000000 2000000000\n", "output": "2000000000.0\n"}]',
    2000,
    256
),
(
    78,
    'Min Stack（最小栈）',
    'Medium',
    '设计一个支持在常数 `O(1)` 时间内检索当前最小元素的栈，支持以下四种指令：
- `PUSH x`：将整数 `x` 压入栈顶；
- `POP`：弹出栈顶元素；
- `TOP`：输出栈顶元素；
- `GETMIN`：输出当前栈中的最小值。',
    '第一行包含一个正整数 `Q`（`1 <= Q <= 100000`），表示指令条数。
接下来 `Q` 行，每行是一条合法指令（保证执行 `POP`、`TOP`、`GETMIN` 时栈非空，且至少有一条查询指令）。
`x` 满足 32 位有符号整数范围 `[-2^31, 2^31 - 1]`。',
    '按指令顺序，对每条 `TOP` 和 `GETMIN` 各输出一行整数。',
    '[{"input": "7\nPUSH -2\nPUSH 0\nPUSH -3\nGETMIN\nPOP\nTOP\nGETMIN\n", "output": "-3\n0\n-2\n"}, {"input": "5\nPUSH 5\nPUSH 5\nGETMIN\nPOP\nGETMIN\n", "output": "5\n5\n"}]',
    '[{"input": "7\nPUSH -2\nPUSH 0\nPUSH -3\nGETMIN\nPOP\nTOP\nGETMIN\n", "output": "-3\n0\n-2\n"}, {"input": "5\nPUSH 5\nPUSH 5\nGETMIN\nPOP\nGETMIN\n", "output": "5\n5\n"}, {"input": "3\nPUSH 42\nTOP\nGETMIN\n", "output": "42\n42\n"}, {"input": "6\nPUSH -2147483648\nPUSH 2147483647\nGETMIN\nTOP\nPOP\nGETMIN\n", "output": "-2147483648\n2147483647\n-2147483648\n"}, {"input": "8\nPUSH 3\nPUSH 1\nPUSH 2\nPUSH 0\nGETMIN\nPOP\nGETMIN\nPOP\n", "output": "0\n1\n"}]',
    2000,
    256
),
(
    79,
    'Decode String（字符串解码）',
    'Medium',
    '给定一个经过编码的字符串 `s`，编码规则为 `k[encoded_string]`：表示方括号内部的 `encoded_string` 正好重复 `k` 次（`k` 为正整数），且允许任意嵌套。
请返回解码后的原始字符串。',
    '一行一个合法的编码字符串 `s`（仅含数字、小写英文字母、`[` 和 `]`，无空格，解码后长度不超过 `200000`）。',
    '输出一行解码后的字符串。',
    '[{"input": "3[a]2[bc]\n", "output": "aaabcbc\n"}, {"input": "3[a2[c]]\n", "output": "accaccacc\n"}]',
    '[{"input": "3[a]2[bc]\n", "output": "aaabcbc\n"}, {"input": "3[a2[c]]\n", "output": "accaccacc\n"}, {"input": "2[abc]3[cd]ef\n", "output": "abcabccdcdcdef\n"}, {"input": "plain\n", "output": "plain\n"}, {"input": "10[a]\n", "output": "aaaaaaaaaa\n"}, {"input": "2[a2[b3[c]]d]\n", "output": "abcccbcccdabcccbcccd\n"}]',
    2000,
    256
),
(
    80,
    'Daily Temperatures（每日温度）',
    'Medium',
    '给定一个整数数组 `T`，其中 `T[i]` 表示第 `i` 天的气温。请返回一个等长数组 `ans`，其中 `ans[i]` 表示第 `i` 天之后需要等待多少天才会遇到**严格更高**的气温；如果之后再也没有更高气温，则 `ans[i] = 0`。',
    '第一行包含一个正整数 `n`（`1 <= n <= 100000`）。
第二行包含 `n` 个整数，表示每日气温。',
    '输出一行 `n` 个以空格分隔的整数。',
    '[{"input": "8\n73 74 75 71 69 72 76 73\n", "output": "1 1 4 2 1 1 0 0\n"}, {"input": "4\n30 40 50 60\n", "output": "1 1 1 0\n"}]',
    '[{"input": "8\n73 74 75 71 69 72 76 73\n", "output": "1 1 4 2 1 1 0 0\n"}, {"input": "4\n30 40 50 60\n", "output": "1 1 1 0\n"}, {"input": "1\n50\n", "output": "0\n"}, {"input": "5\n50 50 50 50 50\n", "output": "0 0 0 0 0\n"}, {"input": "5\n80 70 60 50 40\n", "output": "0 0 0 0 0\n"}, {"input": "6\n30 30 31 29 29 35\n", "output": "2 1 3 2 1 0\n"}]',
    2000,
    256
),
(
    81,
    'Largest Rectangle in Histogram（柱状图中最大的矩形）',
    'Hard',
    '给定 `n` 个非负整数，表示柱状图中从左到右各根柱子的高度，每根柱子的宽度均为 `1`。请计算柱状图中能够勾勒出的最大矩形面积。',
    '第一行包含一个正整数 `n`（`1 <= n <= 100000`）。
第二行包含 `n` 个非负整数，表示柱子高度（`0 <= h[i] <= 10^9`）。',
    '输出一个整数，表示最大矩形面积（可能超出 32 位整数范围）。',
    '[{"input": "6\n2 1 5 6 2 3\n", "output": "10\n"}, {"input": "2\n2 4\n", "output": "4\n"}]',
    '[{"input": "6\n2 1 5 6 2 3\n", "output": "10\n"}, {"input": "2\n2 4\n", "output": "4\n"}, {"input": "1\n0\n", "output": "0\n"}, {"input": "1\n7\n", "output": "7\n"}, {"input": "5\n3 3 3 3 3\n", "output": "15\n"}, {"input": "4\n1000000000 1000000000 1000000000 1000000000\n", "output": "4000000000\n"}]',
    2000,
    256
),
(
    82,
    'Kth Largest Element in an Array（数组中的第 K 个最大元素）',
    'Medium',
    '给定一个包含 `n` 个整数的数组和一个整数 `k`（`1 <= k <= n`）。请找出数组排序后的第 `k` 个最大元素（重复元素分别计数）。',
    '第一行包含两个整数 `n` 和 `k`（`1 <= k <= n <= 100000`）。
第二行包含 `n` 个整数（范围 `[-10^9, 10^9]`）。',
    '输出一个整数，表示第 `k` 大的元素。',
    '[{"input": "6 2\n3 2 1 5 6 4\n", "output": "5\n"}, {"input": "9 4\n3 2 3 1 2 4 5 5 6\n", "output": "4\n"}]',
    '[{"input": "6 2\n3 2 1 5 6 4\n", "output": "5\n"}, {"input": "9 4\n3 2 3 1 2 4 5 5 6\n", "output": "4\n"}, {"input": "1 1\n-9\n", "output": "-9\n"}, {"input": "5 5\n10 20 30 40 50\n", "output": "10\n"}, {"input": "5 1\n-10 -2 -5 -20 -1\n", "output": "-1\n"}, {"input": "6 3\n7 7 7 7 7 7\n", "output": "7\n"}]',
    2000,
    256
),
(
    83,
    'Top K Frequent Elements（前 K 个高频元素）',
    'Medium',
    '给定一个包含 `n` 个整数的数组和一个正整数 `k`（保证 `k` 不超过数组中不同元素的个数）。请找出出现频率最高的 `k` 个元素（若频率相同，优先选取数值较小的元素）。为了保证输出唯一，最终请将这 `k` 个元素按**数值升序**输出。',
    '第一行包含两个整数 `n` 和 `k`（`1 <= k <= n <= 100000`）。
第二行包含 `n` 个整数（范围 `[-10^9, 10^9]`）。',
    '输出一行 `k` 个整数（按数值升序排列），以单个空格分隔。',
    '[{"input": "6 2\n1 1 1 2 2 3\n", "output": "1 2\n"}, {"input": "1 1\n1\n", "output": "1\n"}]',
    '[{"input": "6 2\n1 1 1 2 2 3\n", "output": "1 2\n"}, {"input": "1 1\n1\n", "output": "1\n"}, {"input": "6 2\n4 4 1 1 2 2\n", "output": "1 2\n"}, {"input": "7 3\n-1 -1 -2 -2 -2 5 5\n", "output": "-2 -1 5\n"}, {"input": "5 1\n9 8 7 8 9\n", "output": "8\n"}, {"input": "8 2\n10 20 30 30 20 20 10 10\n", "output": "10 20\n"}]',
    2000,
    256
),
(
    84,
    'Find Median from Data Stream（数据流的中位数）',
    'Hard',
    '设计一个支持动态添加整数并随时查询中位数的数据结构，支持以下两种操作：
- `ADD x`：将整数 `x` 加入数据流；
- `MEDIAN`：输出当前数据流中所有已加入元素的中位数，保留 1 位小数。',
    '第一行包含一个正整数 `Q`（`1 <= Q <= 100000`），表示操作次数。
接下来 `Q` 行，每行是 `ADD x` 或 `MEDIAN`（保证执行 `MEDIAN` 时数据流非空，且至少有一次 `MEDIAN` 查询）。
`x` 满足 32 位有符号整数范围 `[-2^31, 2^31 - 1]`。',
    '按操作顺序，每次 `MEDIAN` 输出一行保留 1 位小数的实数。',
    '[{"input": "5\nADD 1\nADD 2\nMEDIAN\nADD 3\nMEDIAN\n", "output": "1.5\n2.0\n"}, {"input": "4\nADD -1\nMEDIAN\nADD -2\nMEDIAN\n", "output": "-1.0\n-1.5\n"}]',
    '[{"input": "5\nADD 1\nADD 2\nMEDIAN\nADD 3\nMEDIAN\n", "output": "1.5\n2.0\n"}, {"input": "4\nADD -1\nMEDIAN\nADD -2\nMEDIAN\n", "output": "-1.0\n-1.5\n"}, {"input": "2\nADD 42\nMEDIAN\n", "output": "42.0\n"}, {"input": "7\nADD 6\nMEDIAN\nADD 10\nMEDIAN\nADD 2\nADD 6\nMEDIAN\n", "output": "6.0\n8.0\n6.0\n"}, {"input": "6\nADD 2147483647\nADD 2147483647\nMEDIAN\nADD -2147483648\nADD -2147483648\nMEDIAN\n", "output": "2147483647.0\n-0.5\n"}, {"input": "7\nADD 5\nADD 1\nADD 9\nADD 3\nMEDIAN\nADD 7\nMEDIAN\n", "output": "4.0\n5.0\n"}]',
    2000,
    256
),
(
    85,
    'Best Time to Buy and Sell Stock（买卖股票的最佳时机）',
    'Easy',
    '给定长度为 $n$ 的非负整数数组 `prices`，其中 `prices[i]` 表示某只股票在第 $i$ 天的价格。
你只能选择**某一天买入**该股票，并在**之后的某一天卖出**（不能在同一天买入又卖出）。
请计算你能获得的最大利润；如果无法获取正利润，返回 `0`。',
    '第一行包含一个整数 $n$（$1 \le n \le 10^5$）。
第二行包含 $n$ 个整数 `prices[0], ..., prices[n-1]`（$0 \le \text{prices}[i] \le 10^9$），以空格分隔。',
    '输出一个整数，表示最大利润。',
    '[{"input": "6\n7 1 5 3 6 4\n", "output": "5\n"}, {"input": "5\n7 6 4 3 1\n", "output": "0\n"}]',
    '[{"input": "6\n7 1 5 3 6 4\n", "output": "5\n"}, {"input": "5\n7 6 4 3 1\n", "output": "0\n"}, {"input": "1\n10\n", "output": "0\n"}, {"input": "5\n5 5 5 5 5\n", "output": "0\n"}, {"input": "2\n0 1000000000\n", "output": "1000000000\n"}, {"input": "8\n3 8 2 5 1 9 4 10\n", "output": "9\n"}]',
    2000,
    256
),
(
    86,
    'Jump Game（跳跃游戏）',
    'Medium',
    '给定长度为 $n$ 的非负整数数组 `nums`，你初始位于下标 `0`。
数组中的每个元素 `nums[i]` 表示你在位置 `i` 时最多可以向后跳跃的步数。
请判断是否能够到达最后一个下标 `n - 1`。',
    '第一行包含一个整数 $n$（$1 \le n \le 10^5$）。
第二行包含 $n$ 个非负整数 `nums[0], ..., nums[n-1]`（$0 \le \text{nums}[i] \le 10^5$），以空格分隔。',
    '如果可以到达最后一个下标，输出 `true`；否则输出 `false`。',
    '[{"input": "5\n2 3 1 1 4\n", "output": "true\n"}, {"input": "5\n3 2 1 0 4\n", "output": "false\n"}]',
    '[{"input": "5\n2 3 1 1 4\n", "output": "true\n"}, {"input": "5\n3 2 1 0 4\n", "output": "false\n"}, {"input": "1\n0\n", "output": "true\n"}, {"input": "2\n0 1\n", "output": "false\n"}, {"input": "4\n2 0 0 0\n", "output": "false\n"}, {"input": "6\n2 5 0 0 1 0\n", "output": "true\n"}]',
    2000,
    256
),
(
    87,
    'Jump Game II（跳跃游戏 II）',
    'Medium',
    '给定长度为 $n$ 的非负整数数组 `nums`，你初始位于下标 `0`，且题目保证一定能够到达最后一个下标 `n - 1`。
每个元素 `nums[i]` 表示你在位置 `i` 时最多可以向后跳跃的步数。
请返回到达最后一个下标所需的**最少跳跃次数**。',
    '第一行包含一个整数 $n$（$1 \le n \le 10^5$）。
第二行包含 $n$ 个非负整数 `nums[0], ..., nums[n-1]`（$0 \le \text{nums}[i] \le 10^5$），保证终点可达。',
    '输出一个整数，表示到达终点的最少跳跃次数。',
    '[{"input": "5\n2 3 1 1 4\n", "output": "2\n"}, {"input": "5\n2 3 0 1 4\n", "output": "2\n"}]',
    '[{"input": "5\n2 3 1 1 4\n", "output": "2\n"}, {"input": "5\n2 3 0 1 4\n", "output": "2\n"}, {"input": "1\n0\n", "output": "0\n"}, {"input": "2\n1 0\n", "output": "1\n"}, {"input": "6\n1 1 1 1 1 0\n", "output": "5\n"}, {"input": "10\n5 6 4 4 6 9 4 4 7 4\n", "output": "2\n"}]',
    2000,
    256
),
(
    88,
    'Partition Labels（划分字母区间）',
    'Medium',
    '给定一个仅包含小写英文字母的字符串 `s`。我们要把 `s` 划分成尽可能多的连续片段，使得每种字母最多只出现在**一个**片段中。
请按从左到右的顺序输出每个片段的长度。',
    '一行包含一个仅由小写英文字母组成的字符串 `s`（$1 \le |s| \le 5 \times 10^4$）。',
    '一行输出若干个整数，表示划分后各片段的长度，以空格分隔。',
    '[{"input": "ababcbacadefegdehijhklij\n", "output": "9 7 8\n"}, {"input": "eccbbbbdec\n", "output": "10\n"}]',
    '[{"input": "ababcbacadefegdehijhklij\n", "output": "9 7 8\n"}, {"input": "eccbbbbdec\n", "output": "10\n"}, {"input": "a\n", "output": "1\n"}, {"input": "abcdef\n", "output": "1 1 1 1 1 1\n"}, {"input": "aaaaaa\n", "output": "6\n"}, {"input": "abacdcfeeg\n", "output": "3 3 1 2 1\n"}]',
    2000,
    256
),
(
    89,
    'Climbing Stairs（爬楼梯）',
    'Easy',
    '你正在爬一段共有 $n$ 阶的楼梯。每次你可以向上爬 `1` 阶或 `2` 阶。
请问一共有多少种不同的方法可以爬到楼顶？',
    '一行包含一个整数 $n$（$1 \le n \le 90$）。',
    '输出一个整数，表示到达第 $n$ 阶的不同方案数。',
    '[{"input": "2\n", "output": "2\n"}, {"input": "3\n", "output": "3\n"}]',
    '[{"input": "2\n", "output": "2\n"}, {"input": "3\n", "output": "3\n"}, {"input": "1\n", "output": "1\n"}, {"input": "5\n", "output": "8\n"}, {"input": "45\n", "output": "1836311903\n"}, {"input": "90\n", "output": "4660046610375530309\n"}]',
    2000,
    256
),
(
    90,
    'Pascal''s Triangle（杨辉三角）',
    'Easy',
    '给定一个正整数 $n$，请生成杨辉三角的前 $n$ 行。
在杨辉三角中，每行的首尾元素均为 `1`，其余每个元素等于其正上方与左上方两个元素之和。',
    '一行包含一个整数 $n$（$1 \le n \le 30$）。',
    '共输出 $n$ 行。第 $i$ 行（$1 \le i \le n$）包含 $i$ 个整数，以空格分隔。',
    '[{"input": "5\n", "output": "1\n1 1\n1 2 1\n1 3 3 1\n1 4 6 4 1\n"}, {"input": "1\n", "output": "1\n"}]',
    '[{"input": "5\n", "output": "1\n1 1\n1 2 1\n1 3 3 1\n1 4 6 4 1\n"}, {"input": "1\n", "output": "1\n"}, {"input": "2\n", "output": "1\n1 1\n"}, {"input": "3\n", "output": "1\n1 1\n1 2 1\n"}, {"input": "7\n", "output": "1\n1 1\n1 2 1\n1 3 3 1\n1 4 6 4 1\n1 5 10 10 5 1\n1 6 15 20 15 6 1\n"}, {"input": "10\n", "output": "1\n1 1\n1 2 1\n1 3 3 1\n1 4 6 4 1\n1 5 10 10 5 1\n1 6 15 20 15 6 1\n1 7 21 35 35 21 7 1\n1 8 28 56 70 56 28 8 1\n1 9 36 84 126 126 84 36 9 1\n"}]',
    2000,
    256
),
(
    91,
    'House Robber（打家劫舍）',
    'Medium',
    '一条街道上排着 $n$ 间房屋，第 $i$ 间房屋中存放着 `nums[i]` 的非负金额。
相邻的两间房屋装有联动报警系统，不能同时被选取。
请计算在不触发报警的前提下，能够获取的最大总金额。',
    '第一行包含一个整数 $n$（$1 \le n \le 10^5$）。
第二行包含 $n$ 个非负整数 `nums[0], ..., nums[n-1]`（$0 \le \text{nums}[i] \le 10^9$），以空格分隔。',
    '输出一个整数，表示最大总金额。',
    '[{"input": "4\n1 2 3 1\n", "output": "4\n"}, {"input": "5\n2 7 9 3 1\n", "output": "12\n"}]',
    '[{"input": "4\n1 2 3 1\n", "output": "4\n"}, {"input": "5\n2 7 9 3 1\n", "output": "12\n"}, {"input": "1\n42\n", "output": "42\n"}, {"input": "4\n0 0 0 0\n", "output": "0\n"}, {"input": "4\n2 1 1 2\n", "output": "4\n"}, {"input": "6\n1000000000 1 1 1000000000 1 1000000000\n", "output": "3000000000\n"}]',
    2000,
    256
),
(
    92,
    'Perfect Squares（完全平方数）',
    'Medium',
    '给定一个正整数 $n$，请找出若干个完全平方数（如 `1, 4, 9, 16, ...`），使得它们的和等于 $n$，并输出所需完全平方数的**最少个数**。',
    '一行包含一个正整数 $n$（$1 \le n \le 10^4$）。',
    '输出一个整数，表示组成 $n$ 的最少完全平方数个数。',
    '[{"input": "12\n", "output": "3\n"}, {"input": "13\n", "output": "2\n"}]',
    '[{"input": "12\n", "output": "3\n"}, {"input": "13\n", "output": "2\n"}, {"input": "1\n", "output": "1\n"}, {"input": "7\n", "output": "4\n"}, {"input": "100\n", "output": "1\n"}, {"input": "9999\n", "output": "4\n"}]',
    2000,
    256
),
(
    93,
    'Coin Change（零钱兑换）',
    'Medium',
    '给定 $n$ 种不同面额的硬币（每种硬币数量无限）和一个目标总金额 `amount`。
请计算凑出总金额 `amount` 所需的**最少硬币枚数**；如果无法凑出，输出 `-1`。
特别地，当 `amount == 0` 时，最少硬币枚数为 `0`。',
    '第一行包含两个整数 $n$ 和 `amount`（$1 \le n \le 100$，$0 \le \text{amount} \le 10^4$）。
第二行包含 $n$ 个正整数 `coins[0], ..., coins[n-1]`（$1 \le \text{coins}[i] \le 10^9$），表示各硬币面额。',
    '输出一个整数，表示凑成目标金额的最少硬币数；若无解输出 `-1`。',
    '[{"input": "3 11\n1 2 5\n", "output": "3\n"}, {"input": "1 3\n2\n", "output": "-1\n"}]',
    '[{"input": "3 11\n1 2 5\n", "output": "3\n"}, {"input": "1 3\n2\n", "output": "-1\n"}, {"input": "1 0\n1\n", "output": "0\n"}, {"input": "3 6\n1 3 4\n", "output": "2\n"}, {"input": "3 6249\n186 419 83\n", "output": "38\n"}, {"input": "4 6249\n186 419 83 408\n", "output": "20\n"}]',
    2000,
    256
),
(
    94,
    'Word Break（单词拆分）',
    'Medium',
    '给定一个非空字符串 `s` 和一个包含 $m$ 个单词的字典 `wordDict`。
请判断 `s` 是否可以由 `wordDict` 中的一个或多个单词拼接而成。字典中的单词可以重复使用。',
    '第一行包含一个仅由小写英文字母组成的字符串 `s`（$1 \le |s| \le 1000$）。
第二行包含一个整数 $m$（$1 \le m \le 1000$）。
第三行包含 $m$ 个以空格分隔的非空小写字符串，表示字典 `wordDict`。',
    '如果可以拆分，输出 `true`；否则输出 `false`。',
    '[{"input": "leetcode\n2\nleet code\n", "output": "true\n"}, {"input": "catsandog\n5\ncats dog sand and cat\n", "output": "false\n"}]',
    '[{"input": "leetcode\n2\nleet code\n", "output": "true\n"}, {"input": "catsandog\n5\ncats dog sand and cat\n", "output": "false\n"}, {"input": "applepenapple\n2\napple pen\n", "output": "true\n"}, {"input": "a\n1\na\n", "output": "true\n"}, {"input": "a\n1\nb\n", "output": "false\n"}, {"input": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaab\n5\na aa aaa aaaa aaaaa\n", "output": "false\n"}]',
    2000,
    256
),
(
    95,
    'Maximum Product Subarray（乘积最大子数组）',
    'Medium',
    '给定一个长度为 $n$ 的整数数组 `nums`（元素可为正数、负数或零）。
请找出乘积最大的**非空连续子数组**，并输出该最大乘积。',
    '第一行包含一个整数 $n$（$1 \le n \le 10^5$）。
第二行包含 $n$ 个整数 `nums[0], ..., nums[n-1]`（题目保证任意连续子数组的乘积均在 64 位有符号整数范围内）。',
    '输出一个整数，表示最大连续子数组乘积。',
    '[{"input": "4\n2 3 -2 4\n", "output": "6\n"}, {"input": "3\n-2 0 -1\n", "output": "0\n"}]',
    '[{"input": "4\n2 3 -2 4\n", "output": "6\n"}, {"input": "3\n-2 0 -1\n", "output": "0\n"}, {"input": "1\n-5\n", "output": "-5\n"}, {"input": "3\n-2 3 -4\n", "output": "24\n"}, {"input": "5\n-2 3 -4 -1 -2\n", "output": "48\n"}, {"input": "4\n100000 100000 -100 -1\n", "output": "1000000000000\n"}]',
    2000,
    256
),
(
    96,
    'Partition Equal Subset Sum（分割等和子集）',
    'Medium',
    '给定一个只包含正整数的数组 `nums`（长度为 $n$）。
请判断是否可以把这个数组分割成两个非空子集，使得两个子集的元素之和相等。',
    '第一行包含一个整数 $n$（$1 \le n \le 200$）。
第二行包含 $n$ 个正整数 `nums[0], ..., nums[n-1]`（$1 \le \text{nums}[i] \le 100$），以空格分隔。',
    '如果可以分割为两个等和子集，输出 `true`；否则输出 `false`。',
    '[{"input": "4\n1 5 11 5\n", "output": "true\n"}, {"input": "4\n1 2 3 5\n", "output": "false\n"}]',
    '[{"input": "4\n1 5 11 5\n", "output": "true\n"}, {"input": "4\n1 2 3 5\n", "output": "false\n"}, {"input": "1\n10\n", "output": "false\n"}, {"input": "2\n7 7\n", "output": "true\n"}, {"input": "4\n2 2 3 5\n", "output": "false\n"}, {"input": "8\n3 3 3 4 5 1 1 2\n", "output": "true\n"}]',
    2000,
    256
),
(
    97,
    'Longest Valid Parentheses（最长有效括号）',
    'Hard',
    '给定一个只包含 `''(''` 和 `'')''` 的字符串 `s`（若为空串则输入为 `EMPTY`）。
请找出最长的**格式正确且连续**的有效括号子串的长度。',
    '一行包含一个仅由 `''(''` 和 `'')''` 组成的字符串（$0 \le |s| \le 10^5$）；当字符串为空时，输入为 `EMPTY`。',
    '输出一个整数，表示最长有效括号子串的长度。',
    '[{"input": "(()\n", "output": "2\n"}, {"input": ")()())\n", "output": "4\n"}]',
    '[{"input": "(()\n", "output": "2\n"}, {"input": ")()())\n", "output": "4\n"}, {"input": "EMPTY\n", "output": "0\n"}, {"input": "()(())\n", "output": "6\n"}, {"input": "((((((\n", "output": "0\n"}, {"input": "(()())(())(()\n", "output": "10\n"}]',
    2000,
    256
),
(
    98,
    'Unique Paths（不同路径）',
    'Medium',
    '一个机器人位于一个 $m \times n$ 网格的左上角 `(0, 0)`。
机器人每次只能**向下**或**向右**移动一步。请问从左上角到达右下角 `(m - 1, n - 1)` 共有多少条不同的路径？',
    '一行包含两个正整数 $m$ 和 $n$（$1 \le m, n \le 30$）。',
    '输出一个整数，表示不同路径的总数。',
    '[{"input": "3 7\n", "output": "28\n"}, {"input": "3 2\n", "output": "3\n"}]',
    '[{"input": "3 7\n", "output": "28\n"}, {"input": "3 2\n", "output": "3\n"}, {"input": "1 1\n", "output": "1\n"}, {"input": "1 10\n", "output": "1\n"}, {"input": "10 10\n", "output": "48620\n"}, {"input": "25 25\n", "output": "32247603683100\n"}]',
    2000,
    256
),
(
    99,
    'Minimum Path Sum（最小路径和）',
    'Medium',
    '给定一个包含非负整数的 $m \times n$ 网格 `grid`。请找出一条从左上角 `(0, 0)` 到右下角 `(m - 1, n - 1)` 的路径，使得路径上的数字总和最小。每次只能**向下**或**向右**移动一步。',
    '第一行包含两个正整数 $m$ 和 $n$（$1 \le m, n \le 500$）。
接下来 $m$ 行，每行包含 $n$ 个非负整数（$0 \le \text{grid}[i][j] \le 10^6$），以空格分隔。',
    '输出一个整数，表示从左上角到右下角的最小路径和。',
    '[{"input": "3 3\n1 3 1\n1 5 1\n4 2 1\n", "output": "7\n"}, {"input": "2 3\n1 2 3\n4 5 6\n", "output": "12\n"}]',
    '[{"input": "3 3\n1 3 1\n1 5 1\n4 2 1\n", "output": "7\n"}, {"input": "2 3\n1 2 3\n4 5 6\n", "output": "12\n"}, {"input": "1 1\n42\n", "output": "42\n"}, {"input": "1 4\n5 0 3 2\n", "output": "10\n"}, {"input": "4 1\n2\n3\n1\n4\n", "output": "10\n"}, {"input": "4 4\n1 1000000 1000000 1000000\n2 3 1000000 1000000\n1000000 4 5 1000000\n1000000 1000000 6 7\n", "output": "28\n"}]',
    2000,
    256
),
(
    100,
    'Longest Palindromic Substring（最长回文子串）',
    'Medium',
    '给定一个非空字符串 `s`，请找出其中最长的**回文子串**。
如果有多个长度相同的最长回文子串，请输出**起始下标最靠左**（即最先出现）的那一个。',
    '一行包含一个仅由大小写字母和数字组成的非空字符串 `s`（$1 \le |s| \le 2000$）。',
    '输出一行字符串，表示最靠左的最长回文子串。',
    '[{"input": "babad\n", "output": "bab\n"}, {"input": "cbbd\n", "output": "bb\n"}]',
    '[{"input": "babad\n", "output": "bab\n"}, {"input": "cbbd\n", "output": "bb\n"}, {"input": "a\n", "output": "a\n"}, {"input": "abcdef\n", "output": "a\n"}, {"input": "abacdfgdcaba\n", "output": "aba\n"}, {"input": "forgeeksskeegfor\n", "output": "geeksskeeg\n"}]',
    2000,
    256
),
(
    101,
    'Longest Common Subsequence（最长公共子序列）',
    'Medium',
    '给定两个字符串 `text1` 和 `text2`，请返回它们的**最长公共子序列**的长度；如果不存在公共子序列，返回 `0`。（子序列不要求在原串中连续，但必须保持相对顺序。）',
    '两行，分别包含一个仅由小写英文字母组成的非空字符串 `text1` 和 `text2`（$1 \le |\text{text1}|, |\text{text2}| \le 1000$）。',
    '输出一个整数，表示最长公共子序列的长度。',
    '[{"input": "abcde\nace\n", "output": "3\n"}, {"input": "abc\ndef\n", "output": "0\n"}]',
    '[{"input": "abcde\nace\n", "output": "3\n"}, {"input": "abc\ndef\n", "output": "0\n"}, {"input": "abc\nabc\n", "output": "3\n"}, {"input": "a\na\n", "output": "1\n"}, {"input": "bsbininm\njmjkbkjkv\n", "output": "1\n"}, {"input": "oxcpqrsvwf\nshmtulqrypy\n", "output": "2\n"}]',
    2000,
    256
),
(
    102,
    'Single Number（只出现一次的数字）',
    'Easy',
    '给定一个非空整数数组 `nums`（长度为奇数 $n$）。除某个元素只出现**一次**外，其余每个元素均恰好出现**两次**。请找出那个只出现一次的元素，要求时间复杂度 $O(n)$、额外空间复杂度 $O(1)$。',
    '第一行包含一个正奇数 $n$（$1 \le n \le 10^5$）。
第二行包含 $n$ 个整数（在 32 位有符号整数范围内），以空格分隔。',
    '输出一个整数，表示只出现一次的元素。',
    '[{"input": "3\n2 2 1\n", "output": "1\n"}, {"input": "5\n4 1 2 1 2\n", "output": "4\n"}]',
    '[{"input": "3\n2 2 1\n", "output": "1\n"}, {"input": "5\n4 1 2 1 2\n", "output": "4\n"}, {"input": "1\n99\n", "output": "99\n"}, {"input": "5\n-3 7 -3 7 -100\n", "output": "-100\n"}, {"input": "7\n0 5 0 9 5 9 -2147483648\n", "output": "-2147483648\n"}, {"input": "9\n10 20 30 40 50 40 30 20 10\n", "output": "50\n"}]',
    2000,
    256
),
(
    103,
    'Majority Element（多数元素）',
    'Easy',
    '给定一个长度为 $n$ 的整数数组 `nums`，题目保证其中存在一个**多数元素**，其出现次数严格大于 $\lfloor n / 2 \rfloor$。
请找出该多数元素，要求时间复杂度 $O(n)$、额外空间复杂度 $O(1)$。',
    '第一行包含一个正整数 $n$（$1 \le n \le 10^5$）。
第二行包含 $n$ 个整数（在 32 位有符号整数范围内），以空格分隔。',
    '输出一个整数，表示多数元素。',
    '[{"input": "3\n3 2 3\n", "output": "3\n"}, {"input": "7\n2 2 1 1 1 2 2\n", "output": "2\n"}]',
    '[{"input": "3\n3 2 3\n", "output": "3\n"}, {"input": "7\n2 2 1 1 1 2 2\n", "output": "2\n"}, {"input": "1\n-7\n", "output": "-7\n"}, {"input": "5\n-1 2 -1 3 -1\n", "output": "-1\n"}, {"input": "4\n5 5 5 1\n", "output": "5\n"}, {"input": "9\n1 2 3 4 5 5 5 5 5\n", "output": "5\n"}]',
    2000,
    256
),
(
    104,
    'Sort Colors（颜色分类）',
    'Medium',
    '给定一个长度为 $n$ 的数组 `nums`，其中每个元素仅取值为 `0`、`1` 或 `2`（分别代表红、白、蓝三种颜色）。
请原地将数组按 `0`、`1`、`2` 的顺序排序，要求尽量只遍历一次且使用常数额外空间。',
    '第一行包含一个正整数 $n$（$1 \le n \le 10^5$）。
第二行包含 $n$ 个整数，取值均为 `0`、`1` 或 `2`，以空格分隔。',
    '一行输出排序后的 $n$ 个整数，以空格分隔。',
    '[{"input": "6\n2 0 2 1 1 0\n", "output": "0 0 1 1 2 2\n"}, {"input": "3\n2 0 1\n", "output": "0 1 2\n"}]',
    '[{"input": "6\n2 0 2 1 1 0\n", "output": "0 0 1 1 2 2\n"}, {"input": "3\n2 0 1\n", "output": "0 1 2\n"}, {"input": "1\n1\n", "output": "1\n"}, {"input": "5\n2 2 2 2 2\n", "output": "2 2 2 2 2\n"}, {"input": "6\n2 2 1 1 0 0\n", "output": "0 0 1 1 2 2\n"}, {"input": "9\n1 2 0 1 2 0 2 1 0\n", "output": "0 0 0 1 1 1 2 2 2\n"}]',
    2000,
    256
),
(
    105,
    'Next Permutation（下一个排列）',
    'Medium',
    '给定一个长度为 $n$ 的整数数组 `nums`，请将其重排为字典序中**下一个更大的排列**。
如果当前排列已经是字典序最大的排列（即整体非递增），则重排为字典序最小的排列（即升序排列）。
要求原地修改，额外空间复杂度为 $O(1)$。',
    '第一行包含一个正整数 $n$（$1 \le n \le 10^5$）。
第二行包含 $n$ 个整数 `nums[0], ..., nums[n-1]`（$-10^9 \le \text{nums}[i] \le 10^9$），以空格分隔。',
    '一行输出重排后的 $n$ 个整数，以空格分隔。',
    '[{"input": "3\n1 2 3\n", "output": "1 3 2\n"}, {"input": "3\n3 2 1\n", "output": "1 2 3\n"}]',
    '[{"input": "3\n1 2 3\n", "output": "1 3 2\n"}, {"input": "3\n3 2 1\n", "output": "1 2 3\n"}, {"input": "3\n1 1 5\n", "output": "1 5 1\n"}, {"input": "3\n1 5 1\n", "output": "5 1 1\n"}, {"input": "1\n7\n", "output": "7\n"}, {"input": "5\n1 3 5 4 2\n", "output": "1 4 2 3 5\n"}]',
    2000,
    256
),
(
    106,
    'Find the Duplicate Number（寻找重复数）',
    'Medium',
    '给定一个长度为 $m$ 的整数数组 `nums`，其中所有元素均落在区间 `[1, m - 1]` 内，且题目保证**恰好有一个**整数重复出现（可能出现两次或更多次）。
请在不修改原数组、且仅使用 $O(1)$ 额外空间的条件下找出这个重复的整数。',
    '第一行包含一个整数 $m$（$2 \le m \le 10^5$）。
第二行包含 $m$ 个整数 `nums[0], ..., nums[m-1]`（$1 \le \text{nums}[i] \le m - 1$），以空格分隔。',
    '输出一个整数，表示数组中唯一重复的那个数。',
    '[{"input": "5\n1 3 4 2 2\n", "output": "2\n"}, {"input": "5\n3 1 3 4 2\n", "output": "3\n"}]',
    '[{"input": "5\n1 3 4 2 2\n", "output": "2\n"}, {"input": "5\n3 1 3 4 2\n", "output": "3\n"}, {"input": "2\n1 1\n", "output": "1\n"}, {"input": "5\n3 3 3 3 3\n", "output": "3\n"}, {"input": "6\n2 5 1 3 4 5\n", "output": "5\n"}, {"input": "10\n4 7 1 9 2 8 6 5 3 7\n", "output": "7\n"}]',
    2000,
    256
)
-- HOT100_APPEND_END
ON DUPLICATE KEY UPDATE NOTHING;

-- 同步自增序列，避免管理员后续新增题目时主键冲突
SELECT setval('problems_id_seq', COALESCE((SELECT MAX(id) FROM problems), 1), true);

-- 权限授予已移至同目录脚本 zz_grant_permissions.sh，
-- 以自动适配 .env 中自定义的 OPENGAUSS_DB / OPENGAUSS_USER。
