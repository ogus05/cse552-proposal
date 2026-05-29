from __future__ import annotations

from dataclasses import dataclass, field
from typing import Generic, Iterable, TypeVar


MAX_SET_SIZE = 8
T = TypeVar("T")


@dataclass(frozen=True, order=True)
class Unit:
    kind: str
    name: str

    def __str__(self) -> str:
        return f"{self.kind}:{self.name}"

    @classmethod
    def parse(cls, text: str) -> "Unit":
        kind, _, name = text.partition(":")
        if not kind or not name:
            raise ValueError(f"invalid unit: {text!r}")
        return cls(kind, name)


@dataclass(frozen=True, order=True)
class FuncToken:
    name: str


@dataclass(frozen=True, order=True)
class ModuleToken:
    name: str


@dataclass(frozen=True, order=True)
class ObjectToken:
    name: str


@dataclass(frozen=True)
class FiniteSetOrTop(Generic[T]):
    is_top: bool = False
    values: frozenset[T] = frozenset()
    cap: int = MAX_SET_SIZE

    @classmethod
    def top(cls, cap: int = MAX_SET_SIZE) -> "FiniteSetOrTop[T]":
        return cls(True, frozenset(), cap)

    @classmethod
    def empty(cls, cap: int = MAX_SET_SIZE) -> "FiniteSetOrTop[T]":
        return cls(False, frozenset(), cap)

    @classmethod
    def of(cls, values: Iterable[T], cap: int = MAX_SET_SIZE) -> "FiniteSetOrTop[T]":
        vals = frozenset(values)
        if len(vals) > cap:
            return cls.top(cap)
        return cls(False, vals, cap)

    def add(self, value: T) -> "FiniteSetOrTop[T]":
        if self.is_top:
            return self
        return self.join(FiniteSetOrTop.of([value], self.cap))

    def join(self, other: "FiniteSetOrTop[T]") -> "FiniteSetOrTop[T]":
        if self.is_top or other.is_top:
            return FiniteSetOrTop.top(max(self.cap, other.cap))
        vals = self.values | other.values
        cap = max(self.cap, other.cap)
        if len(vals) > cap:
            return FiniteSetOrTop.top(cap)
        return FiniteSetOrTop(False, vals, cap)

    def map(self, values: Iterable[T]) -> "FiniteSetOrTop[T]":
        if self.is_top:
            return self
        return FiniteSetOrTop.of(values, self.cap)


TokenSet = FiniteSetOrTop[T]
StringSet = FiniteSetOrTop[str]


@dataclass
class AbsVal:
    funcs: FiniteSetOrTop[FuncToken] = field(default_factory=FiniteSetOrTop.empty)
    modules: FiniteSetOrTop[ModuleToken] = field(default_factory=FiniteSetOrTop.empty)
    strings: FiniteSetOrTop[str] = field(default_factory=FiniteSetOrTop.empty)
    resources: FiniteSetOrTop[Unit] = field(default_factory=FiniteSetOrTop.empty)
    objects: FiniteSetOrTop[ObjectToken] = field(default_factory=FiniteSetOrTop.empty)

    @classmethod
    def bottom(cls) -> "AbsVal":
        return cls()

    @classmethod
    def string(cls, value: str) -> "AbsVal":
        return cls(strings=FiniteSetOrTop.of([value]))

    @classmethod
    def top_string(cls) -> "AbsVal":
        return cls(strings=FiniteSetOrTop.top())

    @classmethod
    def func(cls, name: str) -> "AbsVal":
        return cls(funcs=FiniteSetOrTop.of([FuncToken(name)]))

    @classmethod
    def module(cls, name: str) -> "AbsVal":
        return cls(modules=FiniteSetOrTop.of([ModuleToken(name)]))

    @classmethod
    def resource(cls, unit: Unit) -> "AbsVal":
        return cls(resources=FiniteSetOrTop.of([unit]))

    @classmethod
    def object(cls, name: str) -> "AbsVal":
        return cls(objects=FiniteSetOrTop.of([ObjectToken(name)]))

    def join(self, other: "AbsVal") -> "AbsVal":
        return AbsVal(
            funcs=self.funcs.join(other.funcs),
            modules=self.modules.join(other.modules),
            strings=self.strings.join(other.strings),
            resources=self.resources.join(other.resources),
            objects=self.objects.join(other.objects),
        )

    def is_bottom(self) -> bool:
        return (
            not self.funcs.is_top
            and not self.modules.is_top
            and not self.strings.is_top
            and not self.resources.is_top
            and not self.objects.is_top
            and not self.funcs.values
            and not self.modules.values
            and not self.strings.values
            and not self.resources.values
            and not self.objects.values
        )


@dataclass(frozen=True, order=True)
class UnknownReason:
    file: str
    line: int | None
    reason: str
    detail: str


@dataclass
class FunctionSummary:
    function: str
    early_units: set[Unit] = field(default_factory=set)
    may_output: bool = False
    may_return_without_output: bool = False
    unknowns: list[UnknownReason] = field(default_factory=list)
    return_value: AbsVal = field(default_factory=AbsVal.bottom, repr=False, compare=False)


def concat_strings(left: FiniteSetOrTop[str], right: FiniteSetOrTop[str]) -> FiniteSetOrTop[str]:
    if left.is_top or right.is_top:
        return FiniteSetOrTop.top()
    return FiniteSetOrTop.of((a + b for a in left.values for b in right.values))


def unit_strings(units: Iterable[Unit]) -> list[str]:
    return sorted(str(unit) for unit in units)


def dedupe_unknowns(unknowns: Iterable[UnknownReason]) -> list[UnknownReason]:
    return sorted(set(unknowns), key=lambda u: (u.file, u.line or -1, u.reason, u.detail))
