"""Submit a real cart item and order to the pinned OpenTelemetry Demo."""

from pathlib import Path
import sys
import os
from uuid import uuid4
import grpc

sys.path.insert(0, str(Path(".local/proto").resolve()))
import demo_pb2 as pb
from demo_pb2_grpc import CartServiceStub, CheckoutServiceStub


def place_order():
    user = str(uuid4())
    with (
        grpc.insecure_channel(
            "localhost:" + os.getenv("CART_HOST_PORT", "17070")
        ) as cart,
        grpc.insecure_channel(
            "localhost:" + os.getenv("CHECKOUT_HOST_PORT", "15050")
        ) as checkout,
    ):
        CartServiceStub(cart).AddItem(
            pb.AddItemRequest(
                user_id=user, item=pb.CartItem(product_id="OLJCESPC7Z", quantity=1)
            ),
            timeout=12,
        )
        response = CheckoutServiceStub(checkout).PlaceOrder(
            pb.PlaceOrderRequest(
                user_id=user,
                user_currency="USD",
                email="demo@example.invalid",
                address=pb.Address(
                    street_address="1 Demo Street",
                    city="Seattle",
                    state="WA",
                    country="United States",
                    zip_code="98101",
                ),
                credit_card=pb.CreditCardInfo(
                    credit_card_number="4111111111111111",
                    credit_card_cvv=123,
                    credit_card_expiration_month=12,
                    credit_card_expiration_year=2099,
                ),
            ),
            timeout=30,
        )
        assert len(response.order.items) == 1
        return response.order.order_id


if __name__ == "__main__":
    print(place_order())
