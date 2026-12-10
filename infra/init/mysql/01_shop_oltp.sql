CREATE DATABASE IF NOT EXISTS shop_oltp DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE shop_oltp;

-- 1. 用户表：含敏感个人信息列（供脱敏采样、敏感分级与场景 1 宽表关联）
CREATE TABLE IF NOT EXISTS users (
  user_id BIGINT PRIMARY KEY,
  username VARCHAR(64) NOT NULL,
  phone VARCHAR(32) NOT NULL,
  id_card VARCHAR(32) NOT NULL,
  email VARCHAR(128) NOT NULL,
  city VARCHAR(64) NOT NULL,
  vip_level VARCHAR(16) NOT NULL,
  updated_at DATETIME NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO users (user_id, username, phone, id_card, email, city, vip_level, updated_at) VALUES
  (1001, 'zhangwei',  '13812345678', '110101199003071234', 'zhangwei@example.com',  '北京', 'GOLD',   '2026-12-01 10:00:00'),
  (1002, 'lina',      '13987654321', '310104199208152345', 'lina@example.com',      '上海', 'SILVER', '2026-12-01 10:05:00'),
  (1003, 'wangfang',  '13611223344', '440305198811203456', 'wangfang@example.com',  '深圳', 'VIP',    '2026-12-01 10:10:00'),
  (1004, 'zhaomin',   '13755667788', '330106199505014567', 'zhaomin@example.com',   '杭州', 'NORMAL', '2026-12-01 10:15:00'),
  (1005, 'chenqiang', '13599887766', '510107199109095678', 'chenqiang@example.com', '成都', 'GOLD',   '2026-12-01 10:20:00')
ON DUPLICATE KEY UPDATE updated_at = VALUES(updated_at);

-- 2. 订单表：供场景 1 MySQL -> Doris 宽表增量同步
CREATE TABLE IF NOT EXISTS orders (
  order_id BIGINT PRIMARY KEY,
  user_id BIGINT NOT NULL,
  channel VARCHAR(32) NOT NULL,
  order_amount DECIMAL(12, 2) NOT NULL,
  order_status VARCHAR(32) NOT NULL,
  created_at DATETIME NOT NULL,
  updated_at DATETIME NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO orders (order_id, user_id, channel, order_amount, order_status, created_at, updated_at) VALUES
  (50001, 1001, 'WECHAT_MINI', 299.00,  'PAID', '2026-12-01 11:00:00', '2026-12-01 11:01:00'),
  (50002, 1002, 'APP',         1280.50, 'PAID', '2026-12-01 11:10:00', '2026-12-01 11:12:00'),
  (50003, 1003, 'WEB',         520.00,  'PAID', '2026-12-01 11:20:00', '2026-12-01 11:25:00'),
  (50004, 1001, 'WECHAT_MINI', 88.00,   'PAID', '2026-12-01 12:00:00', '2026-12-01 12:01:00'),
  (50005, 1004, 'DOUYIN',      640.00,  'PAID', '2026-12-01 12:30:00', '2026-12-01 12:32:00'),
  (50006, 1005, 'APP',         1999.00, 'PAID', '2026-12-01 13:00:00', '2026-12-01 13:05:00')
ON DUPLICATE KEY UPDATE updated_at = VALUES(updated_at);

-- 3. 原始访问日志表：故意混入 30% 异常脏数据，供场景 2 触发错误分流率 > 20% 硬中断与受管回滚
CREATE TABLE IF NOT EXISTS raw_access_logs (
  log_id BIGINT PRIMARY KEY,
  user_id_raw VARCHAR(64),
  event_time_raw VARCHAR(64),
  latency_ms INT,
  request_path VARCHAR(128),
  raw_payload TEXT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO raw_access_logs (log_id, user_id_raw, event_time_raw, latency_ms, request_path, raw_payload) VALUES
  (1,  '1001', '2026-12-01 09:00:01', 23,  '/api/orders',  '{"ok":true}'),
  (2,  '1002', '2026-12-01 09:00:02', 41,  '/api/users',   '{"ok":true}'),
  (3,  'BAD_ID', 'invalid-date',      -15, '/api/pay',     'CORRUPTED_LINE_1'),
  (4,  '1003', '2026-12-01 09:00:04', 18,  '/api/items',   '{"ok":true}'),
  (5,  '1004', '2026-12-01 09:00:05', 35,  '/api/cart',    '{"ok":true}'),
  (6,  NULL,   '2026-99-99 99:99:99', -99, '/api/pay',     'CORRUPTED_LINE_2'),
  (7,  '1005', '2026-12-01 09:00:07', 29,  '/api/orders',  '{"ok":true}'),
  (8,  '1001', '2026-12-01 09:00:08', 52,  '/api/search',  '{"ok":true}'),
  (9,  'NaN',  'not-a-timestamp',     -1,  '/api/refund',  'CORRUPTED_LINE_3'),
  (10, '1002', '2026-12-01 09:00:10', 19,  '/api/home',    '{"ok":true}')
ON DUPLICATE KEY UPDATE raw_payload = VALUES(raw_payload);
