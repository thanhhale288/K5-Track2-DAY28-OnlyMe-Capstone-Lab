-- Schema của agent-api (memory hội thoại và bản duyệt HITL), tạo khi volume mới.
\connect agent
CREATE SCHEMA IF NOT EXISTS agent AUTHORIZATION agent_user;
