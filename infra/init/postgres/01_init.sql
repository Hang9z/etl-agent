-- 控制面与 LangGraph Checkpoint 数据库初始化
CREATE DATABASE langgraph;
GRANT ALL PRIVILEGES ON DATABASE etl_agent TO etl_agent;
GRANT ALL PRIVILEGES ON DATABASE langgraph TO etl_agent;
