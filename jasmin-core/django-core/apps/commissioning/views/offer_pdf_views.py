from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.authz.permissions import APIViewRolePermissionsMixin, IsOffice
from core.serializers import ErrorResponseSerializer

from ..errors import OfferGroupNotFound, ResellerNotFound
from ..models import OfferGroup, Reseller
from ..serializers.reseller_requests_serializer import UploadOfferPdfRequestSerializer
from ..services.einvoice_upload import validate_pdf_upload
from ..services.offer_pdf import store_offer_pdf
from ..utils.lookup import get_or_404


class UploadOfferPdfView(APIViewRolePermissionsMixin, APIView):
    read_permission = IsOffice
    write_permission = IsOffice
    parser_classes = (MultiPartParser,)

    @extend_schema(
        summary="Upload the PDF of a reseller's offer email",
        description=(
            "Stores the PDF that ``bulk_send_offers_via_email`` attaches to the "
            "reseller's email of that offer group and week. The newest upload "
            "counts; a PDF that was sent stays as it is."
        ),
        request=UploadOfferPdfRequestSerializer,
        responses={
            204: None,
            400: ErrorResponseSerializer,
            404: ErrorResponseSerializer,
        },
    )
    def post(self, request: Request) -> Response:
        uploaded_file = validate_pdf_upload(request.FILES)
        serializer = UploadOfferPdfRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        offer_group = get_or_404(
            OfferGroup, data["offer_group"], "Offer group", error_cls=OfferGroupNotFound
        )
        reseller = get_or_404(
            Reseller,
            data["reseller"],
            "Reseller",
            error_cls=ResellerNotFound,
            queryset=Reseller.objects.filter(offer_group=offer_group),
        )
        store_offer_pdf(
            offer_group=offer_group,
            reseller=reseller,
            year=data["year"],
            delivery_week=data["delivery_week"],
            uploaded_file=uploaded_file,
        )
        return Response(status=status.HTTP_204_NO_CONTENT)
