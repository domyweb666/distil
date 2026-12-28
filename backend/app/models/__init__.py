from app.models.note import Note
from app.models.note_vector import NoteVector
from app.models.note_trigram import NoteTrigramKey, NoteTrigram
from app.models.attachment import Attachment
from app.models.integration import Integration
from app.models.tag import Tag, NoteTag
from app.models.connection import Connection
from app.models.cluster import TopicCluster, TopicClusterNote
from app.models.supercluster import SuperCluster
from app.models.draft import Draft
from app.models.notification import Notification
from app.models.draft_version import DraftVersion
from app.models.learning_path import LearningPath
from app.models.draft_prerequisite import DraftPrerequisite
from app.models.leiden import LeidenAssignment, LeidenCommunity
from app.models.writing_style import WritingStyle
from app.models.book import Book, BookChapter
from app.models.chat_conversation import ChatConversation

# 註冊 Note 的 ORM 事件（trigram 側表跟著筆記寫入走）。放在最後，等所有 model 都載入。
from app.services import note_trigram_index as _note_trigram_index  # noqa: E402,F401
