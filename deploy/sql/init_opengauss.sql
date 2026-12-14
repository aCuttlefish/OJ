-- ============================================================================
-- OJ Microservices + AI Debug Agent (OpenGauss 5.0 初始化建表与种子数据)
-- 维护人: 彭启诚
-- 说明:
--   1. 在 OpenGauss 容器初始化阶段自动执行，或在目标库 oj_db 下手动执行。
--   2. JSON 字段统一使用 TEXT 存储，确保各语言驱动兼容。
--   3. OpenGauss 5.0 不支持 PostgreSQL 9.5+ 的 ON CONFLICT 语法，必须使用
--      原生 ON DUPLICATE KEY UPDATE NOTHING。
-- ============================================================================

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
-- 预置 5 道经典算法题（覆盖基础验证、边界溢出、栈匹配、DP、时间复杂度 TLE -> AI 优化演示）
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
)
ON DUPLICATE KEY UPDATE NOTHING;

-- 同步自增序列，避免管理员后续新增题目时主键冲突
SELECT setval('problems_id_seq', COALESCE((SELECT MAX(id) FROM problems), 1), true);

-- ============================================================================
-- 权限授予：OpenGauss 容器初始化脚本默认以超管 omm 执行，必须显式将表、序列
-- 和 Schema 权限授予业务用户 oj_user，否则应用连接会报 permission denied。
-- ============================================================================
GRANT ALL PRIVILEGES ON DATABASE oj_db TO oj_user;
GRANT USAGE, CREATE ON SCHEMA public TO oj_user;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO oj_user;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO oj_user;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO oj_user;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO oj_user;
