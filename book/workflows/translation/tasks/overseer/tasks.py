"""The tasks Winslow does itself, each lisan's own on this book's base. They name the overseer because a task
names an agent; none of them ever asks for one. A book whose other workflows start from a base of its own names
that base in the place of BookTask."""

from lisan import tasks
from lisan.tasks import BookTask


class ReadBudget(tasks.ReadBudgetTask, BookTask):
    pass


class TranslatePagesCloudflare(tasks.TranslatePagesCloudflareTask, BookTask):
    dependencies = ReadBudget


class ListLanguage(tasks.ListLanguageTask, BookTask):
    dependencies = TranslatePagesCloudflare


class CheckTranslation(tasks.CheckTranslationTask, BookTask):
    dependencies = ("ReviewTranslation",)


class Stamp(tasks.StampTask, BookTask):
    dependencies = ("ReviewTranslation", CheckTranslation)
