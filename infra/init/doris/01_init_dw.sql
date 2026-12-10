CREATE DATABASE IF NOT EXISTS dw_target;
USE dw_target;

-- 场景 1 正式宽表与错误分流表
CREATE TABLE IF NOT EXISTS dws_order_user_wide (
  order_id BIGINT NOT NULL,
  user_id BIGINT NOT NULL,
  username VARCHAR(64),
  city VARCHAR(64),
  vip_level VARCHAR(16),
  channel VARCHAR(32),
  order_amount DECIMAL(12, 2),
  order_status VARCHAR(32),
  updated_at DATETIME
)
UNIQUE KEY (order_id)
DISTRIBUTED BY HASH(order_id) BUCKETS 4
PROPERTIES ("replication_num" = "1");

CREATE TABLE IF NOT EXISTS dws_order_user_wide__error (
  run_id VARCHAR(64) NOT NULL,
  error_code VARCHAR(64),
  error_reason VARCHAR(512),
  raw_record STRING,
  created_at DATETIME
)
DUPLICATE KEY (run_id)
DISTRIBUTED BY HASH(run_id) BUCKETS 2
PROPERTIES ("replication_num" = "1");

-- 场景 2 访问日志目标表与错误分流表
CREATE TABLE IF NOT EXISTS dwd_access_logs (
  log_id BIGINT NOT NULL,
  user_id BIGINT,
  event_time DATETIME,
  latency_ms INT,
  request_path VARCHAR(128)
)
UNIQUE KEY (log_id)
DISTRIBUTED BY HASH(log_id) BUCKETS 4
PROPERTIES ("replication_num" = "1");

CREATE TABLE IF NOT EXISTS dwd_access_logs__error (
  run_id VARCHAR(64) NOT NULL,
  error_code VARCHAR(64),
  error_reason VARCHAR(512),
  raw_record STRING,
  created_at DATETIME
)
DUPLICATE KEY (run_id)
DISTRIBUTED BY HASH(run_id) BUCKETS 2
PROPERTIES ("replication_num" = "1");
