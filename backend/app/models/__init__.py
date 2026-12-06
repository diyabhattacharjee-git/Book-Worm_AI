"""Import every model so Base.metadata is complete (Alembic, create_all)."""

from app.models.artifacts import ModelArtifact
from app.models.book import (
    Author,
    Book,
    BookEdition,
    ExternalCache,
    Genre,
    book_authors,
    book_genres,
)
from app.models.marketplace import (
    ListingFavorite,
    ListingImage,
    ListingInquiry,
    ListingReport,
    MarketplaceListing,
    MarketplaceProvider,
)
from app.models.media import StoredImage
from app.models.notification import Notification
from app.models.reading import (
    BookshelfEntry,
    Conversation,
    ConversationMessage,
    ReadingGoal,
    ReadingList,
    ReadingListItem,
    ReadingPlan,
    ReadingPlanItem,
    ReadingTask,
)
from app.models.social import (
    AuditLog,
    RecommendationEvaluationRun,
    RecommendationEvent,
    Review,
    ReviewHelpfulVote,
    ReviewReport,
    SearchQuery,
    UserBookInteraction,
)
from app.models.user import EmailOTP, User, UserProfile

__all__ = [
    "ModelArtifact",
    "Author", "Book", "BookEdition", "ExternalCache", "Genre", "book_authors", "book_genres",
    "ListingFavorite", "ListingImage", "ListingInquiry", "ListingReport",
    "MarketplaceListing", "MarketplaceProvider", "Notification", "StoredImage",
    "BookshelfEntry", "Conversation", "ConversationMessage", "ReadingGoal", "ReadingList",
    "ReadingListItem", "ReadingPlan", "ReadingPlanItem", "ReadingTask",
    "AuditLog", "RecommendationEvaluationRun", "RecommendationEvent", "Review", "ReviewHelpfulVote",
    "ReviewReport", "SearchQuery", "UserBookInteraction",
    "EmailOTP", "User", "UserProfile",
]
