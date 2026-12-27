# Testify

Testify is a local QA tool for reviewing changes between two Git commits. It aims to help reviewers identify affected screens and services, plan user journeys, and compare evidence from two application builds.

## Development status

The first milestone covers Git change intake and a portable QA planning skill. Paired browser execution, comparison reports, and navigation discovery are planned.

## First pilot

Choose an authorized repository and a previously tested change. Collect the full base and head commit IDs and the requirements available at the time. Keep historical QA results with the reviewer until the plan is complete. Record missed cases and unsupported assumptions during review.

For browser testing, use synthetic data and independent stores or a verified reset between runs.

## Requirements

Git and Python 3.10 or newer. The planned browser stage uses Playwright and Chromium.
