from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Short = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)
]
Note = Annotated[str, StringConstraints(max_length=20000)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_default=True)


class Project(Strict):
    name: Short
    description: Note = ""
    category: Literal["internal", "client"] = "internal"
    status: Literal["discovery", "planning", "active", "paused", "completed"] = (
        "discovery"
    )
    priority: Literal["low", "medium", "high", "critical"] = "medium"
    target_date: date | None = None
    success_criteria: Note = ""


class Member(Strict):
    name: Short
    role: Short
    skills: list[Short] = Field(default_factory=list, max_length=30)
    hours_per_week: Decimal = Field(
        default=20, ge=0, le=168, max_digits=5, decimal_places=2
    )


class Task(Strict):
    parent_task_id: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=1, max_length=36)
        ]
        | None
    ) = None
    project_id: str
    title: Short
    description: Note = ""
    status: Literal["todo", "in_progress", "blocked", "done"] = "todo"
    priority: Literal["low", "medium", "high", "critical"] = "medium"
    assignee_id: str | None = None
    milestone_id: str | None = None
    estimate_hours: Decimal = Field(
        default=0, ge=0, le=10000, max_digits=8, decimal_places=2
    )
    start_date: date | None = None
    due_date: date | None = None
    dependencies: list[str] = Field(default_factory=list, max_length=100)
    acceptance_criteria: Note = ""

    @model_validator(mode="after")
    def dates(self):
        if self.start_date and self.due_date and self.start_date > self.due_date:
            raise ValueError("Start date must be on or before due date")
        if (
            self.start_date
            and self.due_date
            and (self.due_date - self.start_date).days > 3660
        ):
            raise ValueError("Task schedules must span no more than ten years")
        return self


class Scope(Strict):
    project_id: str
    title: Short
    scope_type: Literal["product", "technical"] = "technical"
    status: Literal["draft", "review", "confirmed"] = "draft"
    problem: Note = ""
    deliverables: Note = ""
    exclusions: Note = ""
    architecture: Note = ""
    frontend: Note = ""
    backend: Note = ""
    data: Note = ""
    integrations: Note = ""
    ai_components: Note = ""
    quality: Note = ""
    deployment: Note = ""
    acceptance_criteria: Note = ""
    assumptions: Note = ""
    risks: Note = ""


class CostLine(Strict):
    label: Short
    category: Literal["labour", "infrastructure", "service", "other"] = "labour"
    quantity: Decimal = Field(ge=0, le=1000000, max_digits=12, decimal_places=2)
    unit_cost: Decimal = Field(ge=0, le=100000000, max_digits=14, decimal_places=2)


class CostSheet(Strict):
    project_id: str
    title: Short
    currency: Literal["GHS", "USD", "EUR", "GBP"] = "GHS"
    lines: list[CostLine] = Field(default_factory=list, max_length=200)
    contingency_percent: Decimal = Field(
        default=10, ge=0, le=100, max_digits=5, decimal_places=2
    )
    markup_percent: Decimal = Field(
        default=0, ge=0, le=1000, max_digits=6, decimal_places=2
    )
    notes: Note = ""


class Milestone(Strict):
    project_id: str
    title: Short
    description: Note = ""
    status: Literal["planned", "active", "completed"] = "planned"
    target_date: date | None = None
    outcome: Note = ""


SCHEMAS = {
    "projects": Project,
    "team": Member,
    "tasks": Task,
    "scopes": Scope,
    "costing": CostSheet,
    "milestones": Milestone,
}


class Operation(Strict):
    kind: Literal[
        "projects",
        "team",
        "tasks",
        "scopes",
        "costing",
        "milestones",
        "comments",
        "github_issue",
        "github_link",
    ]
    action: Literal["create", "update", "delete"]
    record_id: str | None = None
    expected_version: int | None = Field(default=None, ge=1)
    data: dict
    hierarchy_versions: dict[str, int] | None = None

    @model_validator(mode="after")
    def update_version(self):
        if self.kind.startswith("github_") and self.action != "create":
            raise ValueError("GitHub operations support create only")
        if self.action == "delete" and self.kind not in ("comments", "tasks"):
            raise ValueError("Only comments and tasks support deletion")
        if self.action in ("update", "delete") and (
            not self.record_id or self.expected_version is None
        ):
            raise ValueError("Updates require record_id and expected_version")
        if self.action == "create" and (
            self.record_id or self.expected_version is not None
        ):
            raise ValueError("Creates must omit record_id and expected_version")
        return self


class ProposalInput(Strict):
    request_key: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ]
    explanation: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=10, max_length=4000)
    ]
    operations: list[Operation] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def github_single(self):
        if (
            any(op.kind.startswith("github_") for op in self.operations)
            and len(self.operations) != 1
        ):
            raise ValueError("Submit GitHub operations in separate proposals")
        return self


class UpdateInput(Strict):
    expected_version: int = Field(ge=1)
    data: dict


CommentText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=4000, pattern=r"^[^\x00]*$"
    ),
]


class CommentCreate(Strict):
    content: CommentText
    mentions: list[str] = Field(default_factory=list, max_length=50)
    parent_id: str | None = None


class CommentEdit(Strict):
    content: CommentText
    mentions: list[str] = Field(default_factory=list, max_length=50)
    expected_version: int = Field(ge=1)


class CommentDelete(Strict):
    expected_version: int = Field(ge=1)


class CommentTarget(Strict):
    record_kind: Literal["projects", "tasks"]
    record_id: str


class CommentProposalCreate(CommentTarget, CommentCreate):
    pass


class CommentProposalEdit(CommentTarget):
    content: CommentText
    mentions: list[str] = Field(default_factory=list, max_length=50)
