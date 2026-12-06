"""Реестр правил проверки.

Чтобы добавить новую проверку, создайте класс-наследник BaseRule
и добавьте его в ALL_RULES. Порядок списка — порядок вывода результатов.
"""

from core.rules.base import BaseRule, RuleResult
from core.rules.font_rules import FontNameRule, FontSizeRule
from core.rules.heading_rules import HeadingsRule
from core.rules.page_rules import PageMarginsRule, PageNumberingRule, PageSizeRule
from core.rules.paragraph_rules import AlignmentRule, FirstLineIndentRule, LineSpacingRule
from core.rules.structure_rules import RequiredSectionsRule
from core.rules.whitespace_rules import EmptyParagraphsRule, ExtraSpacesRule

ALL_RULES: list[type[BaseRule]] = [
    PageSizeRule,
    PageMarginsRule,
    FontNameRule,
    FontSizeRule,
    LineSpacingRule,
    AlignmentRule,
    FirstLineIndentRule,
    HeadingsRule,
    PageNumberingRule,
    RequiredSectionsRule,
    EmptyParagraphsRule,
    ExtraSpacesRule,
]

RULES_BY_ID: dict[str, type[BaseRule]] = {rule.rule_id: rule for rule in ALL_RULES}

__all__ = ["ALL_RULES", "RULES_BY_ID", "BaseRule", "RuleResult"]
