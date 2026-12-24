from django.db import models
from django.contrib.auth.models import User
from django.contrib.postgres.indexes import GinIndex
from django.core.validators import MinValueValidator
from decimal import Decimal
from uuid import uuid4

def original_path(instance, filename):
    return f"originals/{uuid4().hex}.{filename.rsplit('.',1)[-1].lower()}"

def preview_path(instance, filename):
    return f'previews/{uuid4().hex}.jpg'

class Profile(models.Model):
    user = models.OneToOneField(User,on_delete=models.CASCADE,related_name='profile')
    role = models.CharField(max_length=20,choices=[('customer','Customer'),('photographer','Photographer')],default='customer')
    display_name = models.CharField(max_length=100)
    bio = models.TextField(blank=True)
    location = models.CharField(max_length=100,blank=True)
    website = models.URLField(blank=True)
    email_verified = models.BooleanField(default=False)
    totp_secret = models.CharField(max_length=64,blank=True)
    totp_last_step = models.BigIntegerField(default=-1)
    story = models.TextField(blank=True)
    cover_photo = models.ForeignKey('Photo',on_delete=models.SET_NULL,null=True,blank=True,related_name='+')
    verification_status = models.CharField(max_length=20,choices=[('unverified','Unverified'),('pending','Pending'),('verified','Verified'),('rejected','Rejected')],default='unverified')
    verification_note = models.TextField(blank=True)
    personalization = models.BooleanField(default=True)
    class Meta:
        indexes = [GinIndex(fields=['display_name'], name='profile_name_trgm_ix', opclasses=['gin_trgm_ops'])]

class Category(models.Model):
    name = models.CharField(max_length=80,unique=True)
    class Meta:
        ordering = ['name']
    def __str__(self): return self.name

class Photo(models.Model):
    owner = models.ForeignKey(User,on_delete=models.PROTECT,related_name='photos')
    category = models.ForeignKey(Category,on_delete=models.PROTECT)
    title = models.CharField(max_length=160)
    description = models.TextField()
    price = models.DecimalField(max_digits=10,decimal_places=2,validators=[MinValueValidator(Decimal('0.01'))])
    original = models.ImageField(upload_to=original_path)
    preview = models.ImageField(upload_to=preview_path)
    width = models.PositiveIntegerField()
    height = models.PositiveIntegerField()
    status = models.CharField(max_length=20,choices=[(x,x.title()) for x in ['pending','approved','rejected','withdrawn']],default='pending',db_index=True)
    rights_confirmed = models.BooleanField(default=False)
    license_terms = models.TextField(default='Non-exclusive digital use for personal or commercial projects. Redistribution or resale of the original is prohibited.')
    tags = models.JSONField(default=list,blank=True)
    embedding = models.JSONField(default=list,blank=True)
    dominant_color = models.CharField(max_length=20,blank=True)
    location_name = models.CharField(max_length=150,blank=True)
    latitude = models.DecimalField(max_digits=8,decimal_places=5,null=True,blank=True)
    longitude = models.DecimalField(max_digits=8,decimal_places=5,null=True,blank=True)
    location_kind = models.CharField(max_length=20,default='reported')
    quality_metrics = models.JSONField(default=dict,blank=True)
    file_hash = models.CharField(max_length=64,blank=True,db_index=True)
    perceptual_hash = models.CharField(max_length=16,blank=True)
    duplicate_info = models.JSONField(default=list,blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        ordering = ['-created_at']
        constraints = [models.CheckConstraint(condition=models.Q(price__gt=0),name='positive_photo_price')]
        indexes = [models.Index(fields=['status','category','price']),models.Index(fields=['status','-created_at','id'],name='photo_status_newest_ix'),models.Index(fields=['owner','status','-created_at'],name='photo_owner_status_new_ix'),GinIndex(fields=['title'],name='photo_title_trgm_ix',opclasses=['gin_trgm_ops']),GinIndex(fields=['description'],name='photo_desc_trgm_ix',opclasses=['gin_trgm_ops'])]
    def __str__(self): return self.title

class CartItem(models.Model):
    user = models.ForeignKey(User,on_delete=models.CASCADE)
    photo = models.ForeignKey(Photo,on_delete=models.CASCADE)
    license_kind = models.CharField(max_length=20,default='standard')
    class Meta:
        constraints = [models.UniqueConstraint(fields=['user','photo'],name='unique_cart_photo')]

class Order(models.Model):
    customer = models.ForeignKey(User,on_delete=models.PROTECT,related_name='orders')
    total = models.DecimalField(max_digits=12,decimal_places=2)
    subtotal = models.DecimalField(max_digits=12,decimal_places=2,default=0)
    discount = models.DecimalField(max_digits=12,decimal_places=2,default=0)
    coupon_code = models.CharField(max_length=40,blank=True)
    razorpay_order_id = models.CharField(max_length=100,blank=True,db_index=True)
    currency = models.CharField(max_length=3,default='INR')
    status = models.CharField(max_length=20,choices=[('pending','Pending'),('paid','Paid'),('cancelled','Cancelled')],default='pending')
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ['-created_at']
        constraints = [models.UniqueConstraint(fields=['razorpay_order_id'],condition=~models.Q(razorpay_order_id=''),name='unique_razorpay_order')]

class OrderItem(models.Model):
    order = models.ForeignKey(Order,on_delete=models.PROTECT,related_name='items')
    photo = models.ForeignKey(Photo,on_delete=models.PROTECT)
    title_snapshot = models.CharField(max_length=160)
    price_snapshot = models.DecimalField(max_digits=10,decimal_places=2)
    license_snapshot = models.TextField()
    license_kind = models.CharField(max_length=20,default='standard')
    discount_snapshot = models.DecimalField(max_digits=10,decimal_places=2,default=0)
    fee_snapshot = models.DecimalField(max_digits=10,decimal_places=2,default=0)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['order','photo'],name='unique_order_photo')]

class Payment(models.Model):
    order = models.ForeignKey(Order,on_delete=models.PROTECT,related_name='payments')
    event_ref = models.UUIDField(default=uuid4,unique=True)
    amount = models.DecimalField(max_digits=12,decimal_places=2)
    status = models.CharField(max_length=10,choices=[('success','Success'),('failed','Failed')])
    provider = models.CharField(max_length=20,default='simulator')
    provider_ref = models.CharField(max_length=100,null=True,blank=True,unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

class License(models.Model):
    item = models.OneToOneField(OrderItem,on_delete=models.PROTECT,related_name='license')
    issued_at = models.DateTimeField(auto_now_add=True)
    active = models.BooleanField(default=True)

class Moderation(models.Model):
    photo = models.ForeignKey(Photo,on_delete=models.PROTECT,related_name='decisions')
    actor = models.ForeignKey(User,on_delete=models.PROTECT)
    decision = models.CharField(max_length=20)
    reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

class Report(models.Model):
    photo = models.ForeignKey(Photo,on_delete=models.PROTECT)
    reporter = models.ForeignKey(User,on_delete=models.PROTECT)
    reason = models.TextField()
    kind = models.CharField(max_length=30,default='other')
    resolved = models.BooleanField(default=False)
    resolution = models.TextField(blank=True)
    review_status = models.CharField(max_length=20,choices=[('open','Open'),('investigating','Investigating'),('resolved','Resolved')],default='open')
    investigation_note = models.TextField(blank=True)
    creator_response = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

class DownloadLog(models.Model):
    license = models.ForeignKey(License,on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

class Wishlist(models.Model):
    user = models.ForeignKey(User,on_delete=models.CASCADE)
    photo = models.ForeignKey(Photo,on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['user','photo'],name='unique_wishlist_photo')]

class Review(models.Model):
    user = models.ForeignKey(User,on_delete=models.CASCADE)
    photo = models.ForeignKey(Photo,on_delete=models.CASCADE,related_name='reviews')
    rating = models.PositiveSmallIntegerField()
    comment = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['user','photo'],name='unique_photo_review'),models.CheckConstraint(condition=models.Q(rating__gte=1,rating__lte=5),name='valid_review_rating')]

class Coupon(models.Model):
    code = models.CharField(max_length=40,unique=True)
    percent = models.PositiveSmallIntegerField()
    active = models.BooleanField(default=True)
    expires_at = models.DateTimeField(null=True,blank=True)
    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(percent__gte=1,percent__lte=90),name='valid_coupon_percent')]
    def __str__(self): return self.code

class Payout(models.Model):
    photographer = models.ForeignKey(User,on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=12,decimal_places=2)
    status = models.CharField(max_length=20,choices=[('pending','Pending'),('paid','Paid (simulated)'),('rejected','Rejected')],default='pending')
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(amount__gt=0),name='positive_payout_amount')]

class PhotoView(models.Model):
    user = models.ForeignKey(User,on_delete=models.CASCADE)
    photo = models.ForeignKey(Photo,on_delete=models.CASCADE)
    count = models.PositiveIntegerField(default=1)
    viewed_at = models.DateTimeField(auto_now=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['user','photo'],name='unique_photo_view')]
        indexes = [models.Index(fields=['user','-viewed_at'],name='photoview_user_recent_ix')]
        ordering = ['-viewed_at']

class Follow(models.Model):
    follower = models.ForeignKey(User,on_delete=models.CASCADE,related_name='following_creators')
    creator = models.ForeignKey(User,on_delete=models.CASCADE,related_name='creator_followers')
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['follower','creator'],name='unique_creator_follow'),models.CheckConstraint(condition=~models.Q(follower=models.F('creator')),name='no_self_follow')]

class Collection(models.Model):
    owner = models.ForeignKey(User,on_delete=models.CASCADE,related_name='collections')
    title = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    public = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['owner','title'],name='unique_collection_title')]

class CollectionItem(models.Model):
    collection = models.ForeignKey(Collection,on_delete=models.CASCADE,related_name='items')
    photo = models.ForeignKey(Photo,on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['collection','photo'],name='unique_collection_photo')]

class Competition(models.Model):
    title = models.CharField(max_length=120)
    description = models.TextField()
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    active = models.BooleanField(default=True)
    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(ends_at__gt=models.F('starts_at')),name='valid_competition_period')]

class CompetitionEntry(models.Model):
    competition = models.ForeignKey(Competition,on_delete=models.CASCADE,related_name='entries')
    creator = models.ForeignKey(User,on_delete=models.CASCADE)
    photo = models.ForeignKey(Photo,on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['competition','creator'],name='unique_creator_contest_entry')]

class CompetitionVote(models.Model):
    competition = models.ForeignKey(Competition,on_delete=models.CASCADE)
    entry = models.ForeignKey(CompetitionEntry,on_delete=models.CASCADE,related_name='votes')
    voter = models.ForeignKey(User,on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['competition','voter'],name='unique_contest_vote')]

class PhotographyService(models.Model):
    creator = models.ForeignKey(User,on_delete=models.CASCADE,related_name='photography_services')
    title = models.CharField(max_length=120)
    description = models.TextField()
    price = models.DecimalField(max_digits=10,decimal_places=2)
    duration_minutes = models.PositiveIntegerField(default=60)
    location = models.CharField(max_length=120,blank=True)
    active = models.BooleanField(default=True)
    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(price__gt=0,duration_minutes__gt=0),name='valid_service_price_duration')]

class Booking(models.Model):
    service = models.ForeignKey(PhotographyService,on_delete=models.PROTECT)
    customer = models.ForeignKey(User,on_delete=models.PROTECT)
    scheduled_at = models.DateTimeField()
    price_snapshot = models.DecimalField(max_digits=10,decimal_places=2)
    duration_snapshot = models.PositiveIntegerField()
    message = models.TextField(blank=True)
    status = models.CharField(max_length=20,default='pending',choices=[('pending','Pending'),('confirmed','Confirmed'),('declined','Declined'),('cancelled','Cancelled')])
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['service','scheduled_at'],condition=models.Q(status__in=['pending','confirmed']),name='unique_active_service_slot')]

class MembershipPurchase(models.Model):
    user = models.ForeignKey(User,on_delete=models.PROTECT,related_name='membership_purchases')
    event_ref = models.UUIDField(default=uuid4,unique=True)
    plan = models.CharField(max_length=20,default='plus')
    price = models.DecimalField(max_digits=10,decimal_places=2)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

class PhotoRequest(models.Model):
    customer = models.ForeignKey(User,on_delete=models.PROTECT,related_name='photo_requests')
    title = models.CharField(max_length=120)
    brief = models.TextField()
    budget = models.DecimalField(max_digits=10,decimal_places=2)
    deadline = models.DateField(null=True,blank=True)
    status = models.CharField(max_length=20,default='open',choices=[('open','Open'),('closed','Closed')])
    created_at = models.DateTimeField(auto_now_add=True)

class RequestResponse(models.Model):
    request = models.ForeignKey(PhotoRequest,on_delete=models.CASCADE,related_name='responses')
    creator = models.ForeignKey(User,on_delete=models.PROTECT)
    photo = models.ForeignKey(Photo,on_delete=models.PROTECT,null=True,blank=True)
    message = models.TextField()
    accepted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['request','creator'],name='unique_request_creator_response'),models.UniqueConstraint(fields=['request'],condition=models.Q(accepted=True),name='one_accepted_response')]

class RiskEvent(models.Model):
    user = models.ForeignKey(User,on_delete=models.SET_NULL,null=True,blank=True)
    order = models.ForeignKey(Order,on_delete=models.SET_NULL,null=True,blank=True)
    reason = models.CharField(max_length=160)
    severity = models.CharField(max_length=10,default='medium')
    resolved = models.BooleanField(default=False)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

class Auction(models.Model):
    photo = models.ForeignKey(Photo, on_delete=models.PROTECT, related_name='auctions')
    minimum = models.DecimalField(max_digits=10, decimal_places=2)
    ends_at = models.DateTimeField()
    winner = models.ForeignKey(User, null=True, blank=True, on_delete=models.PROTECT)
    winning_order = models.OneToOneField(Order, null=True, blank=True, on_delete=models.PROTECT)
    closed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

class AuctionBid(models.Model):
    auction = models.ForeignKey(Auction, on_delete=models.CASCADE, related_name='bids')
    bidder = models.ForeignKey(User, on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

class ClientGallery(models.Model):
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name='client_galleries')
    client = models.ForeignKey(User, on_delete=models.CASCADE, related_name='shared_galleries')
    title = models.CharField(max_length=160)
    photos = models.ManyToManyField(Photo, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

class DirectMessage(models.Model):
    sender = models.ForeignKey(User, on_delete=models.CASCADE, related_name='sent_messages')
    recipient = models.ForeignKey(User, on_delete=models.CASCADE, related_name='received_messages')
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)
    class Meta:
        indexes = [models.Index(fields=['recipient', 'sender', 'id'])]

class CopyrightMatch(models.Model):
    owner = models.ForeignKey(User, on_delete=models.CASCADE)
    photo = models.ForeignKey(Photo, on_delete=models.CASCADE)
    source_url = models.URLField(max_length=500, blank=True)
    match_type = models.CharField(max_length=20)
    score = models.FloatField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed = models.BooleanField(default=False)

class CreatorPost(models.Model):
    author = models.ForeignKey(User, on_delete=models.CASCADE)
    kind = models.CharField(max_length=24)
    title = models.CharField(max_length=160)
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    participants = models.ManyToManyField(User, related_name='participating_posts', blank=True)

class MarketplaceRequest(models.Model):
    customer = models.ForeignKey(User, on_delete=models.CASCADE)
    photo = models.ForeignKey(Photo, on_delete=models.PROTECT, null=True, blank=True)
    kind = models.CharField(max_length=24)
    details = models.TextField()
    status = models.CharField(max_length=20, default='requested')
    created_at = models.DateTimeField(auto_now_add=True)


class GiftCard(models.Model):
    order = models.OneToOneField(Order, on_delete=models.PROTECT, related_name='gift_card')
    code = models.UUIDField(default=uuid4, unique=True, editable=False)
    recipient = models.EmailField()
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    balance = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    activated = models.BooleanField(default=False)

class GiftRedemption(models.Model):
    gift = models.ForeignKey(GiftCard, on_delete=models.PROTECT)
    order = models.OneToOneField(Order, on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

class Referral(models.Model):
    referrer = models.ForeignKey(User, on_delete=models.PROTECT, related_name='referrals')
    customer = models.OneToOneField(User, on_delete=models.PROTECT, related_name='referral')
    created_at = models.DateTimeField(auto_now_add=True)

class AffiliateCommission(models.Model):
    referral = models.ForeignKey(Referral, on_delete=models.PROTECT)
    order = models.OneToOneField(Order, on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=20, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)

class Fulfillment(models.Model):
    request = models.OneToOneField(MarketplaceRequest, on_delete=models.PROTECT, related_name='fulfillment')
    order = models.OneToOneField(Order, on_delete=models.PROTECT, null=True, blank=True)
    quote = models.DecimalField(max_digits=10,decimal_places=2)
    address = models.TextField(blank=True)
    tracking = models.CharField(max_length=160,blank=True)
    note = models.TextField(blank=True)
    status = models.CharField(max_length=20,default='quoted')
    created_at = models.DateTimeField(auto_now_add=True)

class PostComment(models.Model):
    post = models.ForeignKey(CreatorPost,on_delete=models.CASCADE,related_name='comments')
    author = models.ForeignKey(User,on_delete=models.CASCADE)
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

class WorkshopRoom(models.Model):
    post = models.OneToOneField(CreatorPost,on_delete=models.CASCADE,related_name='room')
    starts_at = models.DateTimeField()
    join_url = models.URLField(max_length=500)

class AdminAudit(models.Model):
    actor = models.ForeignKey(User,on_delete=models.SET_NULL,null=True)
    action = models.CharField(max_length=100)
    target = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)

class WebMonitor(models.Model):
    photo = models.OneToOneField(Photo,on_delete=models.CASCADE,related_name='web_monitor')
    enabled = models.BooleanField(default=True)
    last_scan = models.DateTimeField(null=True,blank=True)
    last_error = models.CharField(max_length=200,blank=True)

class ExternalIdentity(models.Model):
    user = models.OneToOneField(User,on_delete=models.CASCADE,related_name='google_identity')
    subject = models.CharField(max_length=255,unique=True)
