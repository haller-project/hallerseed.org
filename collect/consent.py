"""
    Wording of the consents, by version.

    Each photo records the version of the wording the contributor accepted (`submissions.consent_version`). The
    version comes from a field of the form served with that wording, not from the code that receives it: a page
    loaded before a change of wording and sent after it is recorded with the wording it showed.

    Versions 1 and 2 belong to an earlier collection form, whose photos share the database:
    Version 1: evaluation, and training of future versions of the reader.
    Version 2: the same, and publication of the photo in the open training dataset.
    Version 3 (contribution API of the site): one consent, LIBRARY, that covers evaluation, training, publication in
    the open training dataset and publication in the test library of the site, under LICENSE, after a review. A
    photo is a library candidate only under LIBRARY_VERSION.

    Only photos with the training consent under a version >= PUBLISHABLE_FROM may be published. A photo with no
    recorded version (NULL) is treated as not publishable.
"""

EVALUATION = "I agree that my photo is kept and used to evaluate the reader."

TRAINING = {
    1: "I also agree that it may be used to train future versions of the reader.",
    2: ("I also agree that it may be used to train future versions of the reader "
        "and published as part of the open training dataset."),
}

VERSION = 2
PUBLISHABLE_FROM = 2

# Contribution API of the static site: a single consent, shown with the license
LIBRARY_VERSION = 3
LICENSE = {"id": "CC0-1.0", "name": "CC0 1.0 (public domain dedication)",
           "url": "https://creativecommons.org/publicdomain/zero/1.0/"}
LIBRARY = ("I agree that my photo is published in the Haller test library under CC0 1.0 (public domain), "
           "so that anyone can reuse it, and that it is used to evaluate and train the reader and published "
           "in its open training dataset. The photo shows a test seed only, and nothing personal.")
TRAINING[LIBRARY_VERSION] = TRAINING[2]   # the library consent includes training and publication

# Condition on `submissions` (alias-free) for a photo whose consent covers publication
PUBLISHABLE_SQL = f"consent_train = 1 AND consent_version >= {PUBLISHABLE_FROM}"


def from_form(value) -> int:
    """Version of the wording a form was served with; a missing or unknown value counts as version 1."""
    try:
        version = int(str(value))
    except (TypeError, ValueError):
        return 1
    return version if version in TRAINING else 1


def publishable(consent_train, consent_version) -> bool:
    return bool(consent_train) and consent_version is not None and consent_version >= PUBLISHABLE_FROM
