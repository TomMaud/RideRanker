
import ast
import json
from django.db import models
from django.conf import settings


class Post(models.Model):
  postid = models.CharField(
      max_length=50, primary_key=True, db_column='PostID'
  )
  PostSubreddit = models.CharField(
      max_length=100, db_column='PostSubreddit', null=True
  )  # <--- Add this field
  posttype = models.CharField(max_length=10, db_column='PostType')
  postlink = models.CharField(max_length=255, db_column='PostLink')
  posttitle = models.CharField(max_length=500, db_column='PostTitle')
  postauthor = models.CharField(
      max_length=100, db_column='PostAuthor', null=True
  )
  postcontent = models.TextField(db_column='PostContent', null=True)
  postdate = models.IntegerField(db_column='PostDate', null=True)
  postscore = models.IntegerField(db_column='PostScore', null=True)

  class Meta:
    indexes = [
        models.Index(fields=['-postdate', '-postid']),
        models.Index(fields=['-postscore', '-postdate', '-postid']),
        models.Index(fields=['posttype']),
        models.Index(fields=['PostSubreddit']),
    ]
    managed = False
    db_table = 'Posts'
    ordering = ['-postdate']

  # ... keep your existing properties (formatted_date, content_as_list, video_embed_info) ...

  @property
  def formatted_date(self):
    from datetime import datetime

    if self.postdate:
      return datetime.fromtimestamp(self.postdate).strftime(
          '%b %d, %Y %H:%M:%S'
      )
    return 'N/A'

  @property
  def content_as_list(self):
    if self.posttype == 'MIP' and self.postcontent:
      try:
        return ast.literal_eval(self.postcontent)
      except (ValueError, SyntaxError):
        return []
    return []

  @property
  def video_embed_info(self):
    """Determines if the video is a direct file, redgifs, or youtube,

    and returns the correct type and embed URL.
    """
    if not self.postcontent:
      return {'type': 'none', 'url': ''}

    url = self.postcontent.strip()

    # 1. Redgifs Handling (e.g., https://www.redgifs.com/watch/xyz -> https://www.redgifs.com/ifr/xyz)
    if 'redgifs.com' in url:
      if '/ifr/' in url:
        embed_url = url
      else:
        # Extract the ID from /watch/xyz or similar paths
        parts = url.split('/')
        gif_id = parts[-1] if parts[-1] else parts[-2]
        embed_url = f'https://www.redgifs.com/ifr/{gif_id}'
      return {'type': 'iframe', 'url': embed_url}

    # 2. YouTube Handling
    elif 'youtube.com' in url or 'youtu.be' in url:
      if 'youtu.be/' in url:
        video_id = url.split('/')[-1].split('?')[0]
      else:
        video_id = url.split('v=')[1].split('&')[0]
      return {'type': 'iframe', 'url': f'https://www.youtube.com/embed/{video_id}'}

    # 3. Direct video file stream (.mp4, .webm)
    elif url.endswith(('.mp4', '.webm', '.mov')):
      return {'type': 'direct', 'url': url}

    # 4. Fallback: treat as generic iframe or link
    else:
      return {'type': 'iframe', 'url': url}


class Comic(models.Model):
  comicid = models.CharField(
      primary_key=True, db_column='ComicID', max_length=255
  )
  comictitle = models.CharField(db_column='ComicTitle', max_length=500)
  comiclink = models.TextField(db_column='ComicLink', blank=True, null=True)
  comicartist = models.CharField(
      db_column='ComicArtist', max_length=255, blank=True, null=True
  )
  comicthumbnail = models.TextField(
      db_column='ComicThumbnail', blank=True, null=True
  )
  comiclength = models.CharField(
      db_column='ComicLength', max_length=50, blank=True, null=True
  )
  comicviews = models.CharField(
      db_column='ComicViews', max_length=50, blank=True, null=True
  )
  comiclikes = models.CharField(
      db_column='ComicLikes', max_length=50, blank=True, null=True
  )
  comicdislikes = models.CharField(
      db_column='ComicDislikes', max_length=50, blank=True, null=True
  )
  comictags = models.TextField(db_column='ComicTags', blank=True, null=True)
  comicpages = models.TextField(db_column='ComicPages', blank=True, null=True)
  comicdate = models.CharField(
      db_column='ComicDate', max_length=100, blank=True, null=True
  )

  @property
  def pages_as_list(self):
    if not self.comicpages:
      return []
    try:
      # Try standard JSON first
      return json.loads(self.comicpages)
    except Exception:
      try:
        # Fallback for Python list string representation (single quotes)
        return ast.literal_eval(self.comicpages)
      except Exception:
        return []

  @property
  def pages_json(self):
    # Always outputs clean, valid JSON for the frontend
    return json.dumps(self.pages_as_list)

  class Meta:
    managed = False
    db_table = 'Comics'


class image_forum(models.Model):
  PostID = models.CharField(
      primary_key=True, db_column='PostID', max_length=255
  )
  PostSender = models.TextField(db_column='PostSender')
  PostTags = models.TextField(db_column='PostTags', blank=True, null=True)
  PostLink = models.CharField(
      db_column='PostLink', max_length=255, blank=True, null=True
  )
  PostContent = models.TextField(
      db_column='PostContent', blank=True, null=True
  )
  PostScore = models.IntegerField(db_column='PostScore', blank=True, null=True
  )
  PostSource = models.CharField(
      db_column='PostSource', max_length=500, blank=True, null=True
  )
  PostThumbnail = models.CharField(
      db_column='PostThumbnail', max_length=50, blank=True, null=True
  )

  class Meta:
    managed = False
    db_table = 'ImagePosts'

class Videos(models.Model):
  VidID = models.CharField(db_column='VidID', max_length=255,primary_key=True)
  VidTitle = models.CharField(db_column='VidTitle', max_length=500)
  VidLink = models.CharField(db_column='VidLink', max_length=500)

  class Meta:
    managed = False
    db_table = 'Videos'

class UserAccount(models.Model):
    """
    Connects a Django user to their existing legacy AccountID.
    Ride tracking continues to use AccountID.
    """
    user = models.OneToOneField(
      settings.AUTH_USER_MODEL,
      on_delete=models.CASCADE,
      related_name='tracker_account'
    )

    account_id = models.IntegerField(
      unique=True,
      db_column='AccountID'
    )
    bio = models.CharField(max_length=500, blank=True, default="")



    class Meta:
      db_table = 'UserAccount'

    def __str__(self):
      return f'{self.user.username} - {self.account_id}'