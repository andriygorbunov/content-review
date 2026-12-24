---
name: goldfish
description: "Prompts that test a design doc, or finished code, in a fresh session with no history. Use when a section of docs/designs/DESIGN.md is ready to be checked before approval, or for the harsh review after a build."
---

# Goldfish checks

Run each check in a **new session with no history**. Give it the doc path and the prompt, and nothing else.
Explaining something in the chat hides a gap in the doc, so put the answer in the doc and start a new session.

Run them in this order.

## 1. Comprehension

> Read `<doc>` and the files it refers to. Don't write code and don't change files. Explain the problem, how the
> system works today, what will change, and why this approach was chosen over the alternatives.
> List anything you had to guess.

**Pass:** the explanation is right and the list of guesses is empty or trivial.

## 2. Critic

> You are a skeptical senior reviewer. Read `<doc>` and the files it refers to. Don't write code and don't change
> files. Find wrong assumptions, missing cases, hidden dependencies, and claims that the code contradicts.
> For each one, name the section, say what would go wrong, and rate it blocker, major or nitpick.

**Pass:** a fresh critic finds only nitpicks. Not every finding is right. Record the ones you reject, and why, under
"Alternatives".

## 3. Readiness

> You will implement `<doc>` in one pass, with nobody to ask. Read it and the files it refers to. Don't write code yet.
> List every question you would need answered first. Then say GO or NO-GO.

**Pass:** GO with no questions. Then a human reads the doc and approves it.

## After the code: harsh review

> Assume this code is poor. Read `<doc>` and the change, and find everything wrong with it: bugs, departures from the
> doc, confusing names, and long stretches with no comment. Be blunt.

**Pass:** the remaining points are trivial.
