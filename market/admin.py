from django.contrib import admin
from .models import Profile, Category, Photo, CartItem, Order, OrderItem, Payment, License, Moderation, Report, DownloadLog, Wishlist, Review, Coupon, Payout
from .models import PhotoView, Follow, Collection, CollectionItem, Competition, CompetitionEntry, CompetitionVote, PhotographyService, Booking, MembershipPurchase, PhotoRequest, RequestResponse, RiskEvent
admin.site.register([Profile,Category,Photo,CartItem,Order,OrderItem,Payment,License,Moderation,Report,DownloadLog,Wishlist,Review,Coupon,Payout])
admin.site.register([PhotoView,Follow,Collection,CollectionItem,Competition,CompetitionEntry,CompetitionVote,PhotographyService,Booking,MembershipPurchase,PhotoRequest,RequestResponse,RiskEvent])
from .models import Auction, AuctionBid, ClientGallery, DirectMessage, CopyrightMatch, CreatorPost, MarketplaceRequest
admin.site.register([Auction,AuctionBid,ClientGallery,DirectMessage,CopyrightMatch,CreatorPost,MarketplaceRequest])
from .models import GiftCard,GiftRedemption,Referral,AffiliateCommission,Fulfillment,PostComment,WorkshopRoom,AdminAudit
admin.site.register([GiftCard,GiftRedemption,Referral,AffiliateCommission,Fulfillment,PostComment,WorkshopRoom,AdminAudit])
from .models import WebMonitor,ExternalIdentity
admin.site.register([WebMonitor,ExternalIdentity])
