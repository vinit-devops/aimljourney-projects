"""An invented course catalogue with searches, relevance labels and viewing histories.

Every label comes from the generator, never from a person. Each item teaches one hidden task, and
each task has several words for the same thing, so a query and a good answer may share no word.
That choice gives meaning-based search something to gain. Task 2 changes WORDS_PER_TASK.
"""

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

Vector = npt.NDArray[np.float64]
Ids = npt.NDArray[np.int64]

TOPICS, TASKS_PER_TOPIC, ITEMS_PER_TASK = 24, 5, 10
WORDS_PER_TOPIC, WORDS_PER_TASK = 10, 6


@dataclass(frozen=True)
class Item:
    id: int
    topic: int
    task: int
    title: list[str]
    text: list[str]
    rating: float  # What the shop can see: the hidden quality plus noise.


@dataclass(frozen=True)
class Query:
    id: int
    words: list[str]
    grades: dict[int, int]  # item id to 1 (useful) or 2 (very useful)


@dataclass(frozen=True)
class Dataset:
    items: list[Item]
    train: list[Query]
    validation: list[Query]
    test: list[Query]


def build(seed: int = 35, queries: int = 400) -> Dataset:
    rng = np.random.default_rng(seed)
    tasks = TOPICS * TASKS_PER_TOPIC
    topic_words = [[f"topic{t}w{i}" for i in range(WORDS_PER_TOPIC)] for t in range(TOPICS)]
    task_words = [[f"task{t}w{i}" for i in range(WORDS_PER_TASK)] for t in range(tasks)]
    common = [f"common{i}" for i in range(60)]

    def pick(words: list[str], count: int) -> list[str]:
        return [words[i] for i in rng.choice(len(words), count, replace=False)]

    items, quality = [], []
    for number in range(tasks * ITEMS_PER_TASK):
        task = number // ITEMS_PER_TASK
        topic = task // TASKS_PER_TOPIC
        stray = topic_words[int(rng.integers(TOPICS))]  # Real descriptions wander off.
        title = pick(task_words[task], 1) + pick(topic_words[topic], 1) + pick(common, 1)
        text = title + pick(task_words[task], 2) + pick(topic_words[topic], 3)
        text += pick(stray, 2) + pick(common, 5)
        quality.append(float(rng.random()))
        rating = round(float(np.clip(quality[-1] + rng.normal(0, 0.2), 0, 1)), 3)
        items.append(Item(number, topic, task, title, text, rating))

    made = []
    for number in range(queries):
        task = int(rng.integers(tasks))
        words = pick(task_words[task], 1) + pick(topic_words[task // TASKS_PER_TOPIC], 1)
        words += pick(common, 1)
        members = range(task * ITEMS_PER_TASK, (task + 1) * ITEMS_PER_TASK)
        grades = {i: 2 if quality[i] >= 0.7 else 1 for i in members if quality[i] >= 0.3}
        made.append(Query(number, words, grades))
    made = [q for q in made if q.grades]
    # Split by query. Splitting by query-item pair would put half an answer in training.
    first, second = int(len(made) * 0.6), int(len(made) * 0.75)
    return Dataset(items, made[:first], made[first:second], made[second:])


def viewing_histories(items: list[Item], users: int = 600, seed: int = 36) -> list[list[int]]:
    """Ordered views. Each person has two favourite tasks and also clicks what is popular."""
    rng = np.random.default_rng(seed)
    fame = rng.zipf(1.6, len(items)).clip(max=200).astype(float)
    fame /= fame.sum()
    histories = []
    for _ in range(users):
        favourites = rng.integers(0, TOPICS * TASKS_PER_TOPIC, 2)
        seen: list[int] = []
        while len(seen) < 8:
            if rng.random() < 0.35:
                item = int(rng.choice(len(items), p=fame))
            else:
                task = int(favourites[int(rng.integers(2))])
                item = task * ITEMS_PER_TASK + int(rng.integers(ITEMS_PER_TASK))
            if item not in seen:
                seen.append(item)
        histories.append(seen)
    return histories
