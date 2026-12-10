"""IAM 请求与响应 Pydantic 模型。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.iam.models import EnvironmentType, RoleType


class LoginRequest(BaseModel):
    """用户名密码登录请求。"""

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class UserRoleBinding(BaseModel):
    """用户在某项目下的角色绑定摘要。"""

    project_id: int
    project_code: str
    project_name: str
    role: RoleType


class UserOut(BaseModel):
    """当前用户信息响应（严禁包含 password_hash）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    email: str
    display_name: str
    is_active: bool
    roles: list[UserRoleBinding] = Field(default_factory=list)


class LoginResponse(BaseModel):
    """登录成功响应。"""

    access_token: str
    token_type: str = "bearer"
    user: UserOut


class DemoUserOut(BaseModel):
    """演示角色切换列表项（不含敏感凭据）。"""

    username: str
    display_name: str
    role_summary: str


class UserBriefOut(BaseModel):
    """可分配项目成员的脱敏用户简表。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    email: str
    display_name: str
    is_active: bool


class ProjectCreate(BaseModel):
    """创建项目请求。"""

    code: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=512)
    environment: EnvironmentType = EnvironmentType.PROD


class ProjectOut(BaseModel):
    """项目信息响应。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    description: str
    environment: str
    created_at: datetime


class MemberAssignRequest(BaseModel):
    """项目成员角色分配请求。"""

    user_id: int = Field(gt=0)
    role: RoleType


class MemberOut(BaseModel):
    """项目成员响应。"""

    id: int
    project_id: int
    user_id: int
    username: str
    display_name: str
    role: RoleType
    created_at: datetime
    separation_notice: str | None = None
