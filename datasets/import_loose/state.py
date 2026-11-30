"""What the Zip Loose Folder page holds, as one typed object.

The two folders and *Group in place* were read back from their widgets; they are fields here, the controls are specs
(``datasets.import_loose.controls``) on one binder, and the controller reads the state through the page. The folders are
kept equal to the page's ``widgets.path_field.PathField``s, which own what a path says about itself. The filename schema
and separator stay with the page's schema picker.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ImportLooseState:
    """The Zip Loose Folder form and what the page knows of its last run."""

    source: str = ""
    destination: str = ""
    #: Group the loose images where they sit and delete the originals, rather than write a new folder.
    in_place: bool = False
    running: bool = False
    #: The folder the last successful run wrote, which *Open dataset in Analyze* opens.
    dest_root: str = ""
