-- 连锁餐饮门店运营智能系统 — MySQL 8 初始化脚本
-- 创建业务数据库与读写/只读分离账号（MCP Server 仅使用只读账号）

CREATE DATABASE IF NOT EXISTS `catering_ops`
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_unicode_ci;

-- 读写账号（仅 FastAPI Backend 事务写库与初始化使用）
CREATE USER IF NOT EXISTS 'catering_rw'@'%' IDENTIFIED BY 'change_me_rw_password';
GRANT ALL PRIVILEGES ON `catering_ops`.* TO 'catering_rw'@'%';

-- 只读账号（仅 MCP Server 数据分析查询使用，物理禁止 INSERT/UPDATE/DELETE/DDL）
CREATE USER IF NOT EXISTS 'catering_ro'@'%' IDENTIFIED BY 'change_me_ro_password';
GRANT SELECT ON `catering_ops`.* TO 'catering_ro'@'%';

FLUSH PRIVILEGES;
